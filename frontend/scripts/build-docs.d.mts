export const DOCS_DIR: string;
export const OUTPUT: string;
export const CHAPTERS: [string, string[]][];
export function buildDocs(): string;
export function committedDocs(): string;
export function docPages(): string[];
