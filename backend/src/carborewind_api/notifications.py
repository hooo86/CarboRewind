"""E-mail notifications over SMTP.

* **Settings** (``app_settings`` row ``smtp``): server, port, security (STARTTLS, implicit TLS
  or none), credentials, sender, recipients, which events to send, digest hour. The password
  is encrypted with ``CARBOREWIND_SECRET_KEY`` (Fernet = AES-128-CBC + HMAC-SHA256) and never
  returned by the API.
* **Outbox** (``notifications`` table): events are queued in the same transaction as the
  change that caused them, then delivered by the scheduler with retries, so a slow or broken
  mail server never blocks the API or loses a message. A ``dedup_key`` sends each digest or
  alert once.
* **Events**: a job that failed for good, a backup finished with item errors, a restore with
  failed items, an agent silent for 30 minutes, a daily digest of unprotected accounts, the
  end of a migration batch, and a mailbox over its sending limit.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import smtplib
import ssl
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Any, Literal

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .config import Settings
from .db.models import (
    Account,
    AccountStatus,
    Agent,
    AgentStatus,
    AppSetting,
    Notification,
    NotificationStatus,
    Snapshot,
    SnapshotStatus,
)
from .scheduling import zone

log = logging.getLogger(__name__)

SMTP_KEY = "smtp"
EVENTS = (
    "job_failed",
    "backup_partial",
    "backup_run",
    "restore_failed",
    "restore_run",
    "agent_offline",
    "daily_digest",
    "migration_done",
    "mail_limit",
    "integrity_failed",
    "integrity_lost",
    "replica_lag",
    "storage_full",
    "server_disk",
    "server_logs",
    "mailbox_quota",
    "password_expiring",
    "archive_report",
    "service_down",
    "service_up",
    "mail_queue",
    "blacklisted",
    "blacklist_cleared",
    "restore_test_failed",
    "ip_blocked",
    "carbonio_autostart",
    "carbonio_autostart_failed",
    "mail_test_failed",
    "mail_test_ok",
    "certificate_expiring",
    "certificate_expired",
    "certificate_renewed",
    "certificate_renew_failed",
    "server_certificate_expiring",
    "server_certificate_expired",
    "server_certificate_renewed",
    "server_certificate_renew_failed",
    "carbonio_upgrade_done",
    "carbonio_upgrade_failed",
)
# Events sent to Telegram by default: the ones someone must act on now.
URGENT_EVENTS = {
    "job_failed",
    "carbonio_upgrade_done",
    "carbonio_upgrade_failed",
    "backup_run",
    "restore_run",
    "agent_offline",
    "integrity_failed",
    "integrity_lost",
    "storage_full",
    "server_disk",
    "server_logs",
    "mail_limit",
    "service_down",
    "service_up",
    "mail_queue",
    "blacklisted",
    "restore_test_failed",
    "ip_blocked",
    "carbonio_autostart",
    "carbonio_autostart_failed",
    "mail_test_failed",
    "mail_test_ok",
    "certificate_expiring",
    "certificate_expired",
    "certificate_renew_failed",
    "server_certificate_expiring",
    "server_certificate_expired",
    "server_certificate_renew_failed",
}
TELEGRAM_KEY = "telegram"
TELEGRAM_API = "https://api.telegram.org"
TELEGRAM_MAX = 4000  # Telegram refuses texts over 4096 characters
MAX_ATTEMPTS = 6
AGENT_SILENCE = timedelta(minutes=30)
Security = Literal["starttls", "ssl", "none"]


class SecretKeyError(RuntimeError):
    pass


def _fernet(settings: Settings) -> Fernet:
    if settings.secret_key is None or len(settings.secret_key.get_secret_value()) < 32:
        raise SecretKeyError("CARBOREWIND_SECRET_KEY (32+ characters) is not configured")
    digest = hashlib.sha256(
        b"carborewind/secrets/v1" + settings.secret_key.get_secret_value().encode()
    ).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(settings: Settings, value: str) -> str:
    return _fernet(settings).encrypt(value.encode()).decode()


def decrypt(settings: Settings, token: str) -> str:
    try:
        return _fernet(settings).decrypt(token.encode()).decode()
    except InvalidToken as exc:  # key changed: the admin must re-enter the password
        raise SecretKeyError("stored secret cannot be decrypted with the current key") from exc


@dataclass
class SmtpConfig:
    enabled: bool = False
    host: str = ""
    port: int = 587
    security: Security = "starttls"
    username: str = ""
    password_enc: str | None = None
    sender: str = ""
    recipients: list[str] = field(default_factory=list)
    events: dict[str, bool] = field(default_factory=lambda: dict.fromkeys(EVENTS, True))
    digest_hour: int = 8
    timezone: str = "UTC"
    language: Literal["fr", "en"] = "fr"
    # Fallback server: used when the main one refuses or cannot be reached.
    fallback_enabled: bool = False
    fallback_host: str = ""
    fallback_port: int = 587
    fallback_security: Security = "starttls"
    fallback_username: str = ""
    fallback_password_enc: str | None = None
    fallback_sender: str = ""  # empty: same sender as the main server

    @property
    def has_fallback(self) -> bool:
        return self.fallback_enabled and bool(self.fallback_host)

    def fallback(self) -> SmtpConfig:
        """The same settings, pointing at the fallback server."""
        return replace(
            self,
            host=self.fallback_host,
            port=self.fallback_port,
            security=self.fallback_security,
            username=self.fallback_username,
            password_enc=self.fallback_password_enc,
            sender=self.fallback_sender or self.sender,
        )

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> SmtpConfig:
        cfg = cls()
        for key, value in (data or {}).items():
            if hasattr(cfg, key):
                setattr(cfg, key, value)
        cfg.events = {**dict.fromkeys(EVENTS, True), **(cfg.events or {})}
        return cfg

    def to_json(self) -> dict[str, Any]:
        return dict(self.__dict__)

    def wants(self, event: str) -> bool:
        return self.enabled and bool(self.recipients) and self.events.get(event, False)


@dataclass
class TelegramConfig:
    enabled: bool = False
    token_enc: str | None = None
    chat_ids: list[str] = field(default_factory=list)
    events: dict[str, bool] = field(default_factory=lambda: {e: e in URGENT_EVENTS for e in EVENTS})

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> TelegramConfig:
        cfg = cls()
        for key, value in (data or {}).items():
            if hasattr(cfg, key):
                setattr(cfg, key, value)
        cfg.events = {**{e: e in URGENT_EVENTS for e in EVENTS}, **(cfg.events or {})}
        return cfg

    def wants(self, event: str) -> bool:
        return (
            self.enabled
            and bool(self.token_enc)
            and bool(self.chat_ids)
            and self.events.get(event, False)
        )


async def load_telegram(db: AsyncSession) -> TelegramConfig:
    row = await db.get(AppSetting, TELEGRAM_KEY)
    return TelegramConfig.from_json(row.value if row else None)


async def save_telegram(db: AsyncSession, cfg: TelegramConfig) -> None:
    value = dict(cfg.__dict__)
    await db.execute(
        insert(AppSetting)
        .values(key=TELEGRAM_KEY, value=value, updated_at=func.now())
        .on_conflict_do_update(
            index_elements=["key"], set_={"value": value, "updated_at": func.now()}
        )
    )


async def load_config(db: AsyncSession) -> SmtpConfig:
    row = await db.get(AppSetting, SMTP_KEY)
    return SmtpConfig.from_json(row.value if row else None)


async def save_config(db: AsyncSession, cfg: SmtpConfig) -> None:
    await db.execute(
        insert(AppSetting)
        .values(key=SMTP_KEY, value=cfg.to_json(), updated_at=func.now())
        .on_conflict_do_update(
            index_elements=["key"], set_={"value": cfg.to_json(), "updated_at": func.now()}
        )
    )


# ------------------------------------------------------------------ messages

TEXTS: dict[str, dict[str, str]] = {
    "fr": {
        "job_failed": "[CarboRewind] Échec : {kind} de {account}",
        "job_failed_body": (
            "Le job {kind} du compte {account} a échoué définitivement.\n\n"
            "Erreur : {error}\nJob : {job}\n"
        ),
        "backup_partial": "[CarboRewind] Sauvegarde partielle de {account}",
        "backup_partial_body": (
            "La sauvegarde n° {seq} du compte {account} est terminée avec {errors} élément(s) "
            "en erreur. Les autres éléments sont sauvegardés et restaurables.\n"
        ),
        "backup_run": (
            "[CarboRewind] Sauvegarde « {name} » : {failed} échec(s), {partial} partielle(s) "
            "sur {total} boîte(s)"
        ),
        "backup_run_body": (
            "La sauvegarde « {name} » lancée le {started} est terminée.\n\n"
            "Boîtes : {total}\nRéussies : {ok}\nPartielles : {partial}\nEn échec : {failed}\n"
            "Annulées : {cancelled}\n\nÉchecs (par erreur) :\n{list}\n\n"
            "Partielles : {partial_list}\n\n"
            "Les boîtes en échec seront de nouveau sauvegardées au prochain passage de la "
            "politique.\n"
        ),
        "restore_failed": "[CarboRewind] Restauration incomplète vers {account}",
        "restore_failed_body": (
            "La restauration vers {account} s'est terminée avec {failed} élément(s) non "
            "restauré(s) ({restored} restauré(s)).\n"
        ),
        "restore_run": (
            "[CarboRewind] Restauration en masse : {failed} échec(s), {partial} incomplète(s) "
            "sur {total} boîte(s)"
        ),
        "restore_run_body": (
            "La restauration en masse lancée le {started} est terminée.\n\n"
            "Boîtes : {total}\nRéussies : {ok}\nIncomplètes : {partial}\nEn échec : {failed}\n"
            "Annulées : {cancelled}\n\nÉchecs (par erreur) :\n{list}\n\n"
            "Incomplètes (éléments non restaurés) : {partial_list}\n\n"
            "Relancer la restauration de ces boîtes en mode « dossiers d'origine » ne crée "
            "pas de doublon.\n"
        ),
        "agent_offline": "[CarboRewind] Agent {agent} silencieux",
        "agent_offline_body": (
            "L'agent {agent} ({host}) n'a pas contacté le serveur depuis {since}. "
            "Aucune sauvegarde ni restauration ne peut s'exécuter.\n"
        ),
        "daily_digest": "[CarboRewind] {count} compte(s) sans sauvegarde depuis 24 h",
        "daily_digest_body": (
            "{count} compte(s) actif(s) n'ont pas de sauvegarde réussie depuis 24 h :\n\n{list}\n"
        ),
        "migration_done": "[CarboRewind] Migration « {batch} » terminée : {failed} échec(s)",
        "migration_done_body": (
            "Le lot de migration « {batch} » n'a plus de tâche en cours.\n\n"
            "Boîtes copiées : {done}\nBoîtes en échec : {failed}\n"
            "Messages copiés : {copied}\nMessages non copiés : {errors}\n\n"
            "Échecs (par erreur) :\n{list}\n"
        ),
        "mail_limit": "[CarboRewind] Limite d'envoi atteinte : {account}",
        "mail_limit_body": (
            "Le compte {account} a atteint une limite d'envoi.\n\n"
            "Mesure : {metric}\nValeur : {value} (seuil {threshold})\nAction : {action}\n"
            "Adresses IP bloquées sur le pare-feu : {ips}\n\n"
            "Si le compte est verrouillé, réactivez-le depuis CarboRewind (Trafic mail) après "
            "avoir changé son mot de passe.\n"
        ),
        "integrity_failed": "[CarboRewind] Corruption détectée dans {target}",
        "integrity_failed_body": (
            "La vérification d'intégrité de {target} a trouvé {count} fichier(s) corrompu(s) "
            "sur {checked} vérifié(s).\nJob : {job}\n\nLes sauvegardes concernées ne sont "
            "plus restaurables depuis cette copie : utilisez l'autre copie et vérifiez le "
            "stockage (disque, NAS).\n"
        ),
        "integrity_lost": "[CarboRewind] {count} sauvegarde(s) disparue(s) du dépôt",
        "integrity_lost_body": (
            "La vérification d'intégrité n'a plus trouvé dans le dépôt {count} sauvegarde(s) de "
            "{accounts} compte(s), prises entre le {first} et le {last}.\n\nElles sont marquées "
            "« perdu » et ne sont plus proposées à la restauration.\n"
            "Comptes sans aucune autre sauvegarde : {without}, et {without_deleted} compte(s) "
            "déjà supprimé(s).\n\nCarboRewind ne les a pas supprimées : cherchez une règle de "
            "nettoyage sur le NAS ou un dépôt recréé. Si vous remettez les fichiers en place, "
            "la prochaine vérification les rendra de nouveau restaurables.\n"
        ),
        "replica_lag": "[CarboRewind] La copie 2 a {hours} h de retard",
        "replica_lag_body": (
            "La copie 2 (deuxième NAS) n'a pas été mise à jour depuis {hours} heures (seuil : "
            "{limit} h). Vérifiez que le partage est accessible.\n"
        ),
        "carbonio_upgrade_done": "[CarboRewind] Carbonio mis à jour sur {server} ({version})",
        "carbonio_upgrade_done_body": (
            "La mise à jour de Carbonio sur {server} est terminée : {before} → {version}. "
            "Sauvegarde de la configuration, paquets, pending-setups, Postfix, agent, "
            "personnalisation, redémarrage et vérifications : tout est bon.\n"
            "Testez l'envoi et la réception depuis le webmail.\n"
        ),
        "carbonio_upgrade_failed": "[CarboRewind] Échec de la mise à jour de Carbonio sur {server}",
        "carbonio_upgrade_failed_body": (
            "La mise à jour de Carbonio sur {server} s'est arrêtée à l'étape « {step} » : "
            "{error}\nRéplication vers le secours suspendue : {paused}.\n"
            "Corrigez puis reprenez depuis la page Mise à jour Carbonio, ou restaurez "
            "l'instantané de la VM (docs/carbonio-update.md).\n"
        ),
        "storage_full": "[CarboRewind] Stockage plein dans {days} jours ({target})",
        "storage_full_body": (
            "Le stockage {target} de l'agent {agent} sera plein dans environ {days} jours : "
            "{free} libres, consommation estimée {rate} par jour.\nBase du calcul : {basis}.\n"
            "Agrandissez-le ou réduisez la rétention.\n"
        ),
        "server_disk": "[CarboRewind] Disque de {agent} rempli à {pct} %",
        "server_disk_body": (
            "Le disque de Carbonio (/opt/zextras) sur {agent} est rempli à {pct} % : il reste "
            "{free} sur {total}. Les journaux (/opt/zextras/log) occupent {logs}.\n\n"
            "Disque plein = Carbonio s'arrête. Cherchez ce qui grossit :\n"
            "  du -xh --max-depth=1 /opt/zextras | sort -h | tail\n"
        ),
        "server_logs": "[CarboRewind] Journaux de {agent} : {size}",
        "server_logs_body": (
            "Le dossier des journaux de Carbonio (/opt/zextras/log) sur {agent} occupe {size}. "
            "Le plus gros fichier est {largest} ({largest_size}).\n\n"
            "Un journal qui grossit aussi vite répète en général une erreur en boucle (par "
            "exemple mailboxd qui ne joint pas LDAP) : regardez ses dernières lignes, corrigez "
            "la cause, puis videz-le avec truncate -s 0 (pas rm : l'espace ne serait pas "
            "rendu tant que le service le garde ouvert).\n"
        ),
        "mailbox_quota": "[CarboRewind] {count} boîte(s) proche(s) de la saturation",
        "mailbox_quota_body": (
            "{count} boîte(s) ont atteint le seuil d'alerte (Supervision → Réglages) :\n\n{list}\n"
        ),
        "password_expiring": "[CarboRewind] {count} mot(s) de passe expire(nt) bientôt",
        "password_expiring_body": (
            "{count} boîte(s) ont un mot de passe expiré ou qui expire dans les {days} jours. "
            "Prévenez les utilisateurs, ou réinitialisez le mot de passe depuis la fiche du "
            "compte dans CarboRewind :\n\n{list}\n"
        ),
        "restore_test_failed": "[CarboRewind] Test de restauration en échec ({source})",
        "restore_test_failed_body": (
            "Le test de restauration automatique de {source} (sauvegarde n° {seq}) vers {target} "
            "a échoué : {restored} message(s) restauré(s) sur {selected}, {failed} en erreur.\n"
            "{error}\nVérifiez le job dans CarboRewind (Jobs) : une restauration réelle pourrait "
            "échouer de la même façon.\n"
        ),
        "blacklisted": "[CarboRewind] Adresse {ip} en liste noire : {zone}",
        "blacklisted_body": (
            "L'adresse {ip} du serveur de messagerie apparaît dans la liste noire {zone} "
            "(code {codes}).\nCertains destinataires risquent de refuser vos messages. Cherchez "
            "la cause (boîte compromise, envoi massif : voir Trafic mail), corrigez-la puis "
            "demandez le retrait sur le site de la liste.\n"
        ),
        "ip_blocked": "[CarboRewind] Adresse IP bloquée par Carbonio : {ip}",
        "ip_blocked_body": (
            "Carbonio a bloqué l'adresse {ip} le {at} après des connexions échouées répétées "
            "({failed} échec(s) dans l'heure ; comptes visés : {accounts}).\nSi c'est une "
            "attaque, rien à faire : le blocage se lève seul à la fin du délai. Si c'est une "
            "adresse légitime (réseau de l'entreprise), débloquez-la dans CarboRewind : Trafic "
            "mail → Connexions échouées et IP bloquées.\nPas d'autre alerte pour cette adresse "
            "pendant 24 heures, même si elle continue d'essayer.\n"
        ),
        "blacklist_cleared": "[CarboRewind] Adresse {ip} retirée de {zone}",
        "blacklist_cleared_body": "L'adresse {ip} n'apparaît plus dans la liste noire {zone}.\n",
        "service_down": "[CarboRewind] Service Carbonio arrêté : {service}",
        "service_down_body": (
            "Le service {service} ne fonctionne plus sur le serveur de l'agent {agent} depuis "
            "{since}.\nSi c'est Amavis ou le MTA, les messages restent dans la file d'attente "
            '(rien n\'est perdu). Vérifiez avec : su - zextras -c "zmcontrol status" ; '
            'redémarrez avec : su - zextras -c "zmcontrol start".\n'
        ),
        "service_up": "[CarboRewind] Service Carbonio rétabli : {service}",
        "service_up_body": "Le service {service} fonctionne à nouveau (arrêté depuis {since}).\n",
        "carbonio_autostart": "[CarboRewind] Redémarrage automatique de Carbonio",
        "carbonio_autostart_body": (
            "Carbonio était arrêté depuis plus de {minutes} minutes sur le serveur de l'agent "
            "{agent} ({down}) : CarboRewind a lancé « zmcontrol start ». Un test d'envoi suit "
            "dès que les services répondent.\nPour une intervention planifiée, suspendez le "
            "redémarrage automatique dans Supervision.\n"
        ),
        "carbonio_autostart_failed": "[CarboRewind] Échec du redémarrage automatique de Carbonio",
        "carbonio_autostart_failed_body": (
            "« zmcontrol start » a échoué sur le serveur de l'agent {agent}. Intervention "
            "nécessaire.\n\n{error}\n"
        ),
        "mail_test_failed": "[CarboRewind] Test d'envoi en échec",
        "mail_test_failed_body": (
            "Le test d'envoi depuis le serveur de l'agent {agent} n'a pas abouti :\n\n{detail}\n\n"
            "Vérifiez la file d'attente et master.cf (Supervision).\n"
        ),
        "mail_test_ok": "[CarboRewind] Carbonio redémarré : l'envoi fonctionne",
        "mail_test_ok_body": (
            "Après le redémarrage automatique, le test d'envoi a réussi :\n\n{detail}\n"
        ),
        "certificate_expiring": "[CarboRewind] Certificat {name} : expire dans {days} jour(s)",
        "certificate_expiring_body": (
            "Le certificat TLS de {name} (serveur de l'agent {agent}) expire le {not_after} "
            "({days} jour(s)).\nPorts : {ports}\n{mode}\n"
            "Cette alerte est répétée toutes les heures jusqu'au renouvellement.\n"
        ),
        "certificate_expired": "[CarboRewind] Certificat {name} EXPIRÉ",
        "certificate_expired_body": (
            "Le certificat TLS de {name} (serveur de l'agent {agent}) a expiré le {not_after} : "
            "les clients mail et les navigateurs refusent la connexion.\nPorts : {ports}\n"
            "{mode}\n"
        ),
        "mode.cert_auto": "Le renouvellement automatique va être tenté par CarboRewind.",
        "mode.cert_manual": (
            "Renouvellement automatique désactivé : activez-le dans Paramètres → Agent, ou "
            "cliquez sur « Renouveler maintenant » dans Supervision."
        ),
        "certificate_renewed": "[CarboRewind] Certificat {name} renouvelé",
        "certificate_renewed_body": (
            "Le certificat de {name} a été renouvelé et déployé dans Carbonio (serveur de "
            "l'agent {agent}) : valable jusqu'au {not_after}.\n"
        ),
        "certificate_renew_failed": "[CarboRewind] Échec du renouvellement du certificat {name}",
        "certificate_renew_failed_body": (
            "Le renouvellement du certificat de {name} (serveur de l'agent {agent}) a échoué :\n\n"
            "{error}\n\nVérifiez que le port 80 de {name} est joignable depuis Internet "
            "(validation Let's Encrypt).\n"
        ),
        "server_certificate_expiring": (
            "[CarboRewind] Certificat HTTPS de CarboRewind ({name}) : expire dans {days} jour(s)"
        ),
        "server_certificate_expiring_body": (
            "Le certificat HTTPS du serveur CarboRewind ({name}) expire le {not_after} "
            "({days} jour(s)).\n{mode}\nCette alerte est répétée chaque jour.\n"
        ),
        "server_certificate_expired": "[CarboRewind] Certificat HTTPS de CarboRewind EXPIRÉ",
        "server_certificate_expired_body": (
            "Le certificat HTTPS du serveur CarboRewind ({name}) a expiré le {not_after} : les "
            "navigateurs et les agents refusent la connexion.\n{mode}\n"
        ),
        "mode.tls_cloudflare": (
            "Let's Encrypt (Cloudflare) : le renouvellement automatique échoue, voir Tableau de "
            "bord → Certificat HTTPS, ou : docker compose -f docker-compose.prod.yml logs acme"
        ),
        "mode.tls_local_ca": (
            "Certificat de l'autorité locale : il est renouvelé de lui-même 30 jours avant "
            "l'expiration ; si ce n'est pas le cas, voir Tableau de bord → Certificat HTTPS "
            "(bouton « Renouveler maintenant »)."
        ),
        "mode.tls_custom": (
            "Certificat fourni (--tls-cert) : installez le nouveau avec install-server.sh "
            "--tls-cert … --tls-key …, ou passez à Let's Encrypt avec --cloudflare."
        ),
        "server_certificate_renewed": "[CarboRewind] Certificat HTTPS de CarboRewind renouvelé",
        "server_certificate_renewed_body": (
            "Le certificat HTTPS du serveur CarboRewind ({name}) a été renouvelé : valable "
            "jusqu'au {not_after}. {mode}\n"
        ),
        "mode.renewed_cloudflare": "Émis par Let's Encrypt ; nginx le recharge de lui-même.",
        "mode.renewed_local_ca": (
            "Émis par l'autorité locale, celle à laquelle les agents et les postes font déjà "
            "confiance ; nginx le recharge de lui-même."
        ),
        "server_certificate_renew_failed": (
            "[CarboRewind] Échec du renouvellement du certificat HTTPS de CarboRewind"
        ),
        "server_certificate_renew_failed_body": (
            "Le renouvellement du certificat HTTPS de {name} a échoué :\n\n{error}\n\n{mode}"
            "\nUne nouvelle tentative a lieu toutes les 12 heures.\n"
        ),
        "mode.renew_failed_cloudflare": (
            "Let's Encrypt (défi DNS Cloudflare) : vérifiez le jeton d'API Cloudflare (droit "
            "Zone → DNS → Modifier sur la zone) : install-server.sh --cloudflare-new-token."
        ),
        "mode.renew_failed_local_ca": (
            "Autorité locale : vérifiez que tls/local-ca.crt et local-ca.key sont présents "
            "(install-server.sh --local-ca les recrée)."
        ),
        "mode.renew_failed_network": (
            "Le serveur CarboRewind n'a pas pu joindre Let's Encrypt ou Cloudflare (résolution "
            "DNS, pare-feu ou proxy) : le jeton Cloudflare n'est pas en cause. Vérifiez sur le "
            "serveur : getent hosts acme-v02.api.letsencrypt.org, puis le DNS de /etc/resolv.conf "
            "et la sortie HTTPS. Le certificat actuel reste valable ; « Renouveler maintenant » "
            "(Tableau de bord) relance un essai."
        ),
        "mail_queue": "[CarboRewind] File d'attente mail : {count} message(s)",
        "mail_queue_body": (
            "La file d'attente du MTA ({agent}) contient {count} message(s) (seuil : {limit}) : "
            "{detail}.\nUn service arrêté (Amavis…) ou un destinataire injoignable bloque "
            "l'envoi.\n"
        ),
        "archive_report": "[CarboRewind] Archivage « {policy} » : {archived} message(s) archivé(s)",
        "archive_report_body": (
            "Passage de la politique d'archivage « {policy} » ({mode}) sur {accounts} compte(s) :\n"
            "- messages concernés : {candidates}\n"
            "- messages archivés : {archived}\n"
            "- messages retirés des boîtes : {removed} ({freed} Gio libérés)\n"
            "- erreurs : {errors} ; comptes en échec : {failed}\n"
        ),
        "mode.simulate": "simulation",
        "mode.copy": "copie seule",
        "mode.archive": "archivage complet",
        "kind.backup": "sauvegarde",
        "kind.restore": "restauration",
        "kind.config_backup": "sauvegarde de la configuration",
        "kind.verify": "vérification",
        "kind.purge": "purge",
        "kind.migrate": "migration",
        "kind.replicate": "copie 2",
        "kind.archive": "archivage",
        "kind.standby_sync": "rejeu sur le secours",
        "kind.server_backup": "sauvegarde du serveur",
        "kind.storage": "stockage",
        "kind.rebuild": "reconstruction",
        "metric.sent_messages_hour": "messages envoyés dans l'heure",
        "metric.sent_recipients_hour": "destinataires dans l'heure",
        "metric.sent_messages_day": "messages envoyés sur 24 h",
        "metric.sent_recipients_day": "destinataires sur 24 h",
        "metric.spam_sent_day": "spams envoyés sur 24 h",
        "action.alert": "alerte seulement",
        "action.lock": "compte verrouillé",
        "action.alert_admin": (
            "alerte seulement (compte administrateur, jamais verrouillé automatiquement)"
        ),
        "action.alert_cap": "alerte seulement (trop de verrouillages automatiques dans l'heure)",
        "target.primary": "la copie 1 (dépôt)",
        "target.replica": "la copie 2 (deuxième NAS)",
        "target.server": "disque du serveur Carbonio",
        "basis.mail": (
            "le courrier reçu et envoyé par {mailboxes} boîte(s) sur {period} jours ({messages} "
            "messages, {volume}) ; la réplication et la migration ne comptent pas"
        ),
        "basis.trend": (
            "la croissance médiane du disque par jour, les jours de copie massive (réplication, "
            "migration) écartés ; l'agent ne mesure pas encore la taille des messages"
        ),
        "test": "[CarboRewind] E-mail de test",
        "test_body": "Les notifications de CarboRewind fonctionnent.\n",
        "never": "jamais",
    },
    "en": {
        "job_failed": "[CarboRewind] Failed: {kind} of {account}",
        "job_failed_body": (
            "The {kind} job of {account} failed for good.\n\nError: {error}\nJob: {job}\n"
        ),
        "backup_run": (
            '[CarboRewind] Backup "{name}": {failed} failed, {partial} partial '
            "out of {total} mailbox(es)"
        ),
        "backup_run_body": (
            'Backup "{name}" started {started} is finished.\n\n'
            "Mailboxes: {total}\nSucceeded: {ok}\nPartial: {partial}\nFailed: {failed}\n"
            "Cancelled: {cancelled}\n\nFailures (by error):\n{list}\n\n"
            "Partial: {partial_list}\n\n"
            "Failed mailboxes are backed up again at the next run of the policy.\n"
        ),
        "backup_partial": "[CarboRewind] Partial backup of {account}",
        "backup_partial_body": (
            "Backup #{seq} of {account} finished with {errors} item(s) in error. The other "
            "items are backed up and restorable.\n"
        ),
        "restore_failed": "[CarboRewind] Incomplete restore into {account}",
        "restore_failed_body": (
            "The restore into {account} finished with {failed} item(s) not restored "
            "({restored} restored).\n"
        ),
        "restore_run": (
            "[CarboRewind] Bulk restore: {failed} failed, {partial} incomplete "
            "out of {total} mailbox(es)"
        ),
        "restore_run_body": (
            "The bulk restore started {started} is finished.\n\n"
            "Mailboxes: {total}\nSucceeded: {ok}\nIncomplete: {partial}\nFailed: {failed}\n"
            "Cancelled: {cancelled}\n\nFailures (by error):\n{list}\n\n"
            "Incomplete (items not restored): {partial_list}\n\n"
            'Restoring these mailboxes again in "original folders" mode creates no '
            "duplicates.\n"
        ),
        "agent_offline": "[CarboRewind] Agent {agent} is silent",
        "agent_offline_body": (
            "Agent {agent} ({host}) has not contacted the server since {since}. No backup or "
            "restore can run.\n"
        ),
        "daily_digest": "[CarboRewind] {count} account(s) without a backup for 24 h",
        "daily_digest_body": (
            "{count} active account(s) have no successful backup in the last 24 h:\n\n{list}\n"
        ),
        "migration_done": '[CarboRewind] Migration "{batch}" finished: {failed} failed',
        "migration_done_body": (
            'Migration batch "{batch}" has no job left running.\n\n'
            "Mailboxes copied: {done}\nMailboxes failed: {failed}\n"
            "Messages copied: {copied}\nMessages not copied: {errors}\n\n"
            "Failures (by error):\n{list}\n"
        ),
        "mail_limit": "[CarboRewind] Sending limit reached: {account}",
        "mail_limit_body": (
            "Account {account} reached a sending limit.\n\n"
            "Metric: {metric}\nValue: {value} (limit {threshold})\nAction: {action}\n"
            "IP addresses blocked on the firewall: {ips}\n\n"
            "If the account is locked, unlock it from CarboRewind (Mail traffic) after "
            "changing its password.\n"
        ),
        "integrity_failed": "[CarboRewind] Corruption found in {target}",
        "integrity_failed_body": (
            "The integrity check of {target} found {count} corrupted file(s) out of {checked} "
            "checked.\nJob: {job}\n\nThe affected backups can no longer be restored from this "
            "copy: use the other copy and check the storage (disk, NAS).\n"
        ),
        "integrity_lost": "[CarboRewind] {count} backup(s) gone from the repository",
        "integrity_lost_body": (
            "The integrity check no longer found {count} backup(s) of {accounts} account(s) in "
            "the repository, taken between {first} and {last}.\n\nThey are marked “lost” and no "
            "longer offered for restore.\n"
            "Accounts without any other backup: {without}, and {without_deleted} account(s) "
            "already deleted.\n\nCarboRewind did not delete them: look for a clean-up rule on "
            "the NAS or a repository created again. If you put the files back, the next check "
            "makes them restorable again.\n"
        ),
        "replica_lag": "[CarboRewind] Copy 2 is {hours} h behind",
        "replica_lag_body": (
            "Copy 2 (second NAS) has not been refreshed for {hours} hours (limit: {limit} h). "
            "Check that the share is reachable.\n"
        ),
        "carbonio_upgrade_done": "[CarboRewind] Carbonio updated on {server} ({version})",
        "carbonio_upgrade_done_body": (
            "The update of Carbonio on {server} is finished: {before} → {version}. "
            "Configuration backup, packages, pending-setups, Postfix, agent, customisation, "
            "reboot and checks: all good.\nTest sending and receiving from the webmail.\n"
        ),
        "carbonio_upgrade_failed": "[CarboRewind] Carbonio update failed on {server}",
        "carbonio_upgrade_failed_body": (
            "The update of Carbonio on {server} stopped at the step « {step} »: {error}\n"
            "Standby replication suspended: {paused}.\n"
            "Fix it and resume from the Carbonio update page, or restore the snapshot of "
            "the VM (docs/carbonio-update.md).\n"
        ),
        "storage_full": "[CarboRewind] Storage full in {days} days ({target})",
        "storage_full_body": (
            "The {target} storage of agent {agent} will be full in about {days} days: {free} "
            "free, estimated consumption {rate} per day.\nBasis: {basis}.\n"
            "Enlarge it or reduce the retention.\n"
        ),
        "server_disk": "[CarboRewind] {agent} disk {pct}% full",
        "server_disk_body": (
            "Carbonio's disk (/opt/zextras) on {agent} is {pct}% full: {free} left out of "
            "{total}. Logs (/opt/zextras/log) use {logs}.\n\n"
            "A full disk stops Carbonio. Find what grows:\n"
            "  du -xh --max-depth=1 /opt/zextras | sort -h | tail\n"
        ),
        "server_logs": "[CarboRewind] {agent} logs: {size}",
        "server_logs_body": (
            "Carbonio's log directory (/opt/zextras/log) on {agent} uses {size}. The largest "
            "file is {largest} ({largest_size}).\n\n"
            "A log growing this fast usually repeats an error in a loop (e.g. mailboxd unable "
            "to reach LDAP): read its last lines, fix the cause, then empty it with "
            "truncate -s 0 (not rm: the space is not freed while the service keeps it open).\n"
        ),
        "mailbox_quota": "[CarboRewind] {count} mailbox(es) nearly full",
        "mailbox_quota_body": (
            "{count} mailbox(es) reached the alert threshold (Monitoring → Settings):\n\n{list}\n"
        ),
        "password_expiring": "[CarboRewind] {count} password(s) expiring soon",
        "password_expiring_body": (
            "{count} mailbox(es) have a password expired or expiring within {days} days. "
            "Warn the users, or reset the password from the account page in CarboRewind:"
            "\n\n{list}\n"
        ),
        "restore_test_failed": "[CarboRewind] Restore test failed ({source})",
        "restore_test_failed_body": (
            "The automatic restore test of {source} (backup #{seq}) into {target} failed: "
            "{restored} message(s) restored out of {selected}, {failed} in error.\n{error}\n"
            "Look at the job in CarboRewind (Jobs): a real restore could fail the same way.\n"
        ),
        "blacklisted": "[CarboRewind] Address {ip} blacklisted: {zone}",
        "blacklisted_body": (
            "The mail server address {ip} is listed in the blacklist {zone} (code {codes}).\n"
            "Some recipients may refuse your messages. Find the cause (compromised mailbox, "
            "mass mailing: see Mail traffic), fix it, then ask for removal on the list's "
            "site.\n"
        ),
        "ip_blocked": "[CarboRewind] IP address blocked by Carbonio: {ip}",
        "ip_blocked_body": (
            "Carbonio blocked the address {ip} at {at} after repeated failed logins "
            "({failed} failure(s) in the hour; targeted accounts: {accounts}).\nIf it is an "
            "attack, nothing to do: the block ends with its delay. If it is a legitimate "
            "address (company network), unblock it in CarboRewind: Mail traffic → Failed "
            "logins and blocked IPs.\nNo other alert for this address for 24 hours, even if "
            "it keeps trying.\n"
        ),
        "blacklist_cleared": "[CarboRewind] Address {ip} removed from {zone}",
        "blacklist_cleared_body": "The address {ip} is no longer listed in {zone}.\n",
        "service_down": "[CarboRewind] Carbonio service down: {service}",
        "service_down_body": (
            "The service {service} has been down on the server of agent {agent} since "
            "{since}.\nIf it is Amavis or the MTA, messages wait in the queue (nothing is "
            'lost). Check with: su - zextras -c "zmcontrol status"; restart with: '
            'su - zextras -c "zmcontrol start".\n'
        ),
        "service_up": "[CarboRewind] Carbonio service back: {service}",
        "service_up_body": "The service {service} works again (down since {since}).\n",
        "carbonio_autostart": "[CarboRewind] Carbonio started automatically",
        "carbonio_autostart_body": (
            "Carbonio had been down for more than {minutes} minutes on the server of agent "
            "{agent} ({down}): CarboRewind ran “zmcontrol start”. A sending test follows as "
            "soon as the services answer.\nFor planned work, pause the automatic start in "
            "Monitoring.\n"
        ),
        "carbonio_autostart_failed": "[CarboRewind] Automatic start of Carbonio failed",
        "carbonio_autostart_failed_body": (
            "“zmcontrol start” failed on the server of agent {agent}. Action needed.\n\n{error}\n"
        ),
        "mail_test_failed": "[CarboRewind] Sending test failed",
        "mail_test_failed_body": (
            "The sending test from the server of agent {agent} did not succeed:\n\n{detail}\n\n"
            "Check the mail queue and master.cf (Monitoring).\n"
        ),
        "mail_test_ok": "[CarboRewind] Carbonio restarted: sending works",
        "mail_test_ok_body": "After the automatic start, the sending test succeeded:\n\n{detail}\n",
        "certificate_expiring": "[CarboRewind] Certificate {name}: expires in {days} day(s)",
        "certificate_expiring_body": (
            "The TLS certificate of {name} (server of agent {agent}) expires on {not_after} "
            "({days} day(s)).\nPorts: {ports}\n{mode}\n"
            "This alert is repeated every hour until it is renewed.\n"
        ),
        "certificate_expired": "[CarboRewind] Certificate {name} EXPIRED",
        "certificate_expired_body": (
            "The TLS certificate of {name} (server of agent {agent}) expired on {not_after}: "
            "mail clients and browsers refuse the connection.\nPorts: {ports}\n{mode}\n"
        ),
        "mode.cert_auto": "CarboRewind will try the automatic renewal.",
        "mode.cert_manual": (
            "Automatic renewal is off: turn it on in Settings → Agent, or click Renew now in "
            "Monitoring."
        ),
        "certificate_renewed": "[CarboRewind] Certificate {name} renewed",
        "certificate_renewed_body": (
            "The certificate of {name} was renewed and deployed into Carbonio (server of agent "
            "{agent}): valid until {not_after}.\n"
        ),
        "certificate_renew_failed": "[CarboRewind] Renewal of certificate {name} failed",
        "certificate_renew_failed_body": (
            "The renewal of the certificate of {name} (server of agent {agent}) failed:\n\n"
            "{error}\n\nCheck that port 80 of {name} is reachable from the Internet "
            "(Let's Encrypt validation).\n"
        ),
        "server_certificate_expiring": (
            "[CarboRewind] HTTPS certificate of CarboRewind ({name}): expires in {days} day(s)"
        ),
        "server_certificate_expiring_body": (
            "The HTTPS certificate of the CarboRewind server ({name}) expires on {not_after} "
            "({days} day(s)).\n{mode}\nThis alert is repeated every day.\n"
        ),
        "server_certificate_expired": "[CarboRewind] HTTPS certificate of CarboRewind EXPIRED",
        "server_certificate_expired_body": (
            "The HTTPS certificate of the CarboRewind server ({name}) expired on {not_after}: "
            "browsers and agents refuse the connection.\n{mode}\n"
        ),
        "mode.tls_cloudflare": (
            "Let's Encrypt (Cloudflare): the automatic renewal fails, see Dashboard → HTTPS "
            "certificate, or: docker compose -f docker-compose.prod.yml logs acme"
        ),
        "mode.tls_local_ca": (
            "Certificate of the local authority: it renews by itself 30 days before expiry; "
            "otherwise see Dashboard → HTTPS certificate (Renew now button)."
        ),
        "mode.tls_custom": (
            "Certificate given with --tls-cert: install the new one with install-server.sh "
            "--tls-cert … --tls-key …, or switch to Let's Encrypt with --cloudflare."
        ),
        "server_certificate_renewed": "[CarboRewind] HTTPS certificate of CarboRewind renewed",
        "server_certificate_renewed_body": (
            "The HTTPS certificate of the CarboRewind server ({name}) was renewed: valid "
            "until {not_after}. {mode}\n"
        ),
        "mode.renewed_cloudflare": "Issued by Let's Encrypt; nginx reloads it by itself.",
        "mode.renewed_local_ca": (
            "Issued by the local authority, already trusted by the agents and the "
            "workstations; nginx reloads it by itself."
        ),
        "server_certificate_renew_failed": (
            "[CarboRewind] Renewal of the CarboRewind HTTPS certificate failed"
        ),
        "server_certificate_renew_failed_body": (
            "The renewal of the HTTPS certificate of {name} failed:\n\n{error}\n\n{mode}"
            "\nAnother attempt is made every 12 hours.\n"
        ),
        "mode.renew_failed_cloudflare": (
            "Let's Encrypt (Cloudflare DNS challenge): check the Cloudflare API token "
            "(permission Zone → DNS → Edit on the zone): install-server.sh --cloudflare-new-token."
        ),
        "mode.renew_failed_local_ca": (
            "Local authority: check that tls/local-ca.crt and local-ca.key are there "
            "(install-server.sh --local-ca creates them again)."
        ),
        "mode.renew_failed_network": (
            "The CarboRewind server could not reach Let's Encrypt or Cloudflare (DNS "
            "resolution, firewall or proxy): the Cloudflare token is not the cause. Check on the "
            "server: getent hosts acme-v02.api.letsencrypt.org, then the DNS of /etc/resolv.conf "
            "and the HTTPS egress. The current certificate stays valid; « Renew now » "
            "(Dashboard) tries again."
        ),
        "mail_queue": "[CarboRewind] Mail queue: {count} message(s)",
        "mail_queue_body": (
            "The MTA queue ({agent}) holds {count} message(s) (threshold: {limit}): "
            "{detail}.\nA stopped service (Amavis…) or an unreachable recipient blocks "
            "delivery.\n"
        ),
        "archive_report": '[CarboRewind] Archiving "{policy}": {archived} message(s) archived',
        "archive_report_body": (
            'Run of the archive policy "{policy}" ({mode}) on {accounts} account(s):\n'
            "- messages selected: {candidates}\n"
            "- messages archived: {archived}\n"
            "- messages removed from the mailboxes: {removed} ({freed} GiB freed)\n"
            "- errors: {errors}; failed accounts: {failed}\n"
        ),
        "mode.simulate": "simulation",
        "mode.copy": "copy only",
        "mode.archive": "full archiving",
        "kind.config_backup": "configuration backup",
        "kind.verify": "verification",
        "kind.migrate": "migration",
        "kind.replicate": "copy 2",
        "kind.archive": "archiving",
        "kind.standby_sync": "standby replay",
        "kind.server_backup": "server backup",
        "metric.sent_messages_hour": "messages sent in the hour",
        "metric.sent_recipients_hour": "recipients in the hour",
        "metric.sent_messages_day": "messages sent in 24 h",
        "metric.sent_recipients_day": "recipients in 24 h",
        "metric.spam_sent_day": "spam sent in 24 h",
        "action.alert": "alert only",
        "action.lock": "account locked",
        "action.alert_admin": "alert only (administrator account, never locked automatically)",
        "action.alert_cap": "alert only (too many automatic locks in the hour)",
        "target.primary": "copy 1 (repository)",
        "target.replica": "copy 2 (second NAS)",
        "target.server": "Carbonio server disk",
        "basis.mail": (
            "the mail received and sent by {mailboxes} mailbox(es) over {period} days "
            "({messages} messages, {volume}); replication and migration do not count"
        ),
        "basis.trend": (
            "the median daily growth of the disk, bulk-copy days (replication, migration) "
            "left out; the agent does not measure message sizes yet"
        ),
        "test": "[CarboRewind] Test e-mail",
        "test_body": "CarboRewind notifications work.\n",
        "never": "never",
    },
}


def _one_line(value: object) -> str:
    return " ".join(str(value).split())[:500]


def local_time(cfg: SmtpConfig, moment: datetime) -> str:
    """``moment`` in the time zone of the notifications, as the reader writes it."""
    text = moment.astimezone(zone(cfg.timezone))
    shown = f"{text:%d/%m/%Y %H:%M}" if cfg.language == "fr" else f"{text:%Y-%m-%d %H:%M}"
    return f"{shown} UTC" if cfg.timezone == "UTC" else shown


def moment(value: object) -> datetime | str:
    """A date kept as ISO text, for :func:`notify`; "?" when there is none."""
    try:
        parsed = datetime.fromisoformat(str(value or ""))
    except ValueError:
        return str(value or "?")
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


async def notify(db: AsyncSession, event: str, dedup_key: str | None = None, **values: Any) -> bool:
    """Queue ``event`` if notifications want it; returns True when queued.

    Runs in the caller's transaction: the message exists only if the change is committed.
    A date among ``values`` is written in the time zone of the notifications.
    """
    cfg = await load_config(db)
    values = {k: local_time(cfg, v) if isinstance(v, datetime) else v for k, v in values.items()}
    telegram = await load_telegram(db)
    channels = [
        (channel, recipients)
        for channel, wanted, recipients in (
            ("email", cfg.wants(event), list(cfg.recipients)),
            ("telegram", telegram.wants(event), list(telegram.chat_ids)),
        )
        if wanted
    ]
    if not channels:
        return False
    texts = TEXTS.get(cfg.language, TEXTS["fr"])
    safe = {k: _one_line(v) if k != "list" else str(v) for k, v in values.items()}
    for key in (
        "kind",
        "metric",
        "action",
        "target",
        "mode",
        "basis",
    ):  # codes with a translated label
        if f"{key}.{safe.get(key)}" in texts:
            safe[key] = texts[f"{key}.{safe[key]}"]
    if "basis" in values:  # the label quotes the figures it is based on
        safe["basis"] = safe["basis"].format(**safe)
    queued = False
    for channel, recipients in channels:
        dedup: str | None = (
            dedup_key if channel == "email" or not dedup_key else f"{dedup_key}:{channel}"
        )
        stmt = insert(Notification).values(
            event=event,
            subject=texts[event].format(**safe),
            body=texts[f"{event}_body"].format(**safe),
            recipients=recipients,
            channel=channel,
            dedup_key=dedup,
        )
        if dedup:
            stmt = stmt.on_conflict_do_nothing(index_elements=["dedup_key"])
        result = await db.execute(stmt.returning(Notification.id))
        queued = result.first() is not None or queued
    return queued


# ------------------------------------------------------------------ sending


class SmtpError(Exception):
    pass


def send_mail(
    settings: Settings,
    cfg: SmtpConfig,
    recipients: list[str],
    subject: str,
    body: str,
    message_id: str | None = None,
) -> None:
    """Send one message synchronously (call from a thread). Raises :class:`SmtpError`.

    ``message_id``: a chosen Message-ID, found again in the Postfix log of the recipient
    (mail tests of Mise à jour Carbonio)."""
    if not cfg.host or not cfg.sender or not recipients:
        raise SmtpError("SMTP server, sender and recipients are required")
    msg = EmailMessage()
    msg["From"] = cfg.sender
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = message_id or make_msgid(domain=cfg.sender.rpartition("@")[2] or None)
    msg["Auto-Submitted"] = "auto-generated"
    msg.set_content(body)
    password = decrypt(settings, cfg.password_enc) if cfg.password_enc else ""
    context = ssl.create_default_context()
    try:
        if cfg.security == "ssl":
            client: smtplib.SMTP = smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=20, context=context)
        else:
            client = smtplib.SMTP(cfg.host, cfg.port, timeout=20)
        with client:
            client.ehlo()
            if cfg.security == "starttls":
                client.starttls(context=context)
                client.ehlo()
            if cfg.username:
                client.login(cfg.username, password)
            client.send_message(msg)
    except (OSError, smtplib.SMTPException) as exc:
        raise SmtpError(f"{type(exc).__name__}: {exc}") from exc


def send_any(
    settings: Settings, cfg: SmtpConfig, recipients: list[str], subject: str, body: str
) -> str | None:
    """Send through the main server, else through the fallback one.

    Returns None when the main server sent it, or the main server's error when the fallback
    did. Raises :class:`SmtpError` when both failed.
    """
    try:
        send_mail(settings, cfg, recipients, subject, body)
        return None
    except (SmtpError, SecretKeyError) as exc:
        if not cfg.has_fallback:
            raise SmtpError(str(exc)) from exc
        primary = str(exc)
    try:
        send_mail(settings, cfg.fallback(), recipients, subject, body)
    except (SmtpError, SecretKeyError) as exc:
        raise SmtpError(f"main server: {primary}; fallback server: {exc}") from exc
    log.warning("main SMTP server failed (%s), message sent by the fallback server", primary)
    return primary


class TelegramError(SmtpError):
    pass


def _telegram_client() -> httpx.Client:
    return httpx.Client(base_url=TELEGRAM_API, timeout=20)


def telegram_call(settings: Settings, token_enc: str, method: str, body: dict[str, Any]) -> Any:
    """Call the Bot API. Errors never carry the token (it is part of the URL)."""
    token = decrypt(settings, token_enc)
    try:
        with _telegram_client() as client:
            response = client.post(f"/bot{token}/{method}", json=body)
    except httpx.HTTPError as exc:
        raise TelegramError(f"Telegram unreachable ({type(exc).__name__})") from None
    try:
        data = response.json()
    except ValueError:
        raise TelegramError(f"Telegram answered HTTP {response.status_code}") from None
    if not data.get("ok"):
        description = str(data.get("description") or f"HTTP {response.status_code}")
        raise TelegramError(f"Telegram: {description.replace(token, '***')[:300]}")
    return data.get("result")


def send_telegram(settings: Settings, cfg: TelegramConfig, chat_ids: list[str], text: str) -> None:
    """Send one plain-text message to every chat (call from a thread)."""
    if not cfg.token_enc or not chat_ids:
        raise TelegramError("Telegram bot token and chat are required")
    if len(text) > TELEGRAM_MAX:
        text = text[: TELEGRAM_MAX - 1] + "…"
    errors = []
    for chat_id in chat_ids:
        try:
            telegram_call(
                settings,
                cfg.token_enc,
                "sendMessage",
                {"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
            )
        except TelegramError as exc:
            errors.append(f"{chat_id}: {exc}")
    if errors:
        raise TelegramError("; ".join(errors))


async def deliver_pending(db: AsyncSession, settings: Settings, now: datetime) -> int:
    """Send due messages of the outbox; retries with backoff. Returns how many were sent."""
    cfg = await load_config(db)
    telegram = await load_telegram(db)
    pending = list(
        await db.scalars(
            select(Notification)
            .where(
                Notification.status == NotificationStatus.PENDING,
                Notification.next_attempt_at <= now,
            )
            .order_by(Notification.id)
            .limit(50)
            .with_for_update(skip_locked=True)
        )
    )
    sent = 0
    for note in pending:
        note.attempts += 1
        try:
            if note.channel == "telegram":
                if not telegram.enabled:
                    raise TelegramError("Telegram notifications are disabled")
                await asyncio.to_thread(
                    send_telegram,
                    settings,
                    telegram,
                    list(note.recipients),
                    f"{note.subject}\n\n{note.body}",
                )
                primary_error = None
            else:
                if not cfg.enabled:
                    raise SmtpError("notifications are disabled")
                primary_error = await asyncio.to_thread(
                    send_any, settings, cfg, list(note.recipients), note.subject, note.body
                )
        except (SmtpError, SecretKeyError) as exc:
            note.error = str(exc)[:1000]
            if note.attempts >= MAX_ATTEMPTS:
                note.status = NotificationStatus.FAILED
            else:
                note.next_attempt_at = now + timedelta(minutes=2**note.attempts)
            log.warning("notification %s not sent: %s", note.id, exc)
            continue
        note.status, note.sent_at = NotificationStatus.SENT, now
        # Sent, but say so when the main server failed: someone should look at it.
        note.error = (
            f"sent by the fallback server; main: {primary_error}"[:1000]
            if (primary_error)
            else None
        )
        sent += 1
    return sent


# ------------------------------------------------------------------ periodic alerts


async def periodic_alerts(db: AsyncSession, now: datetime) -> int:
    """Agent silence and the daily digest; returns how many messages were queued."""
    cfg = await load_config(db)
    if not cfg.enabled:
        return 0
    queued = 0
    texts = TEXTS.get(cfg.language, TEXTS["fr"])
    if cfg.events.get("agent_offline"):
        silent = await db.scalars(
            select(Agent).where(
                Agent.status == AgentStatus.ACTIVE,
                Agent.last_heartbeat_at < now - AGENT_SILENCE,
            )
        )
        for agent in silent:
            since = agent.last_heartbeat_at or now
            queued += await notify(
                db,
                "agent_offline",
                dedup_key=f"agent_offline:{agent.id}:{since:%Y%m%d%H}",
                agent=agent.name,
                host=agent.hostname,
                since=since,
            )
    local = now.astimezone(zone(cfg.timezone))
    if cfg.events.get("daily_digest") and local.hour >= cfg.digest_hour:
        latest_ok = (
            select(func.max(Snapshot.taken_at))
            .where(
                Snapshot.account_id == Account.id,
                Snapshot.status.in_([SnapshotStatus.COMPLETE, SnapshotStatus.PARTIAL]),
            )
            .scalar_subquery()
        )
        rows = (
            await db.execute(
                select(Account.email, latest_ok)
                .where(Account.status == AccountStatus.ACTIVE)
                .where((latest_ok.is_(None)) | (latest_ok < now - timedelta(hours=24)))
                .order_by(Account.email)
            )
        ).all()
        if rows:
            lines = [
                f"- {email} ({texts['never'] if last is None else local_time(cfg, last)})"
                for email, last in rows[:200]
            ]
            if len(rows) > 200:
                lines.append(f"… (+{len(rows) - 200})")
            queued += await notify(
                db,
                "daily_digest",
                dedup_key=f"digest:{local:%Y-%m-%d}",
                count=len(rows),
                list="\n".join(lines),
            )
    return queued
