/** Languages Pressarr can recognise in a downloaded file's text. */
export const EDITION_LANGUAGES = ['en', 'de', 'fr', 'es', 'it', 'nl', 'pt'] as const

export function languageName(code: string, uiLanguage: string): string {
  return new Intl.DisplayNames([uiLanguage], { type: 'language' }).of(code) ?? code
}
