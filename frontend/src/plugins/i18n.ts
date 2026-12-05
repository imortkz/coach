import { createI18n } from 'vue-i18n'
import en from '@/locales/en'
import ru from '@/locales/ru'

// Russian has three plural forms (1 / 2-4 / 5+); the default rule only splits 0/1/many.
function ruPlural(choice: number, choicesLength: number): number {
  if (choicesLength < 3) return choice === 1 ? 0 : 1
  const n = Math.abs(choice)
  const mod10 = n % 10
  const mod100 = n % 100
  if (mod10 === 1 && mod100 !== 11) return 0
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return 1
  return 2
}

const i18n = createI18n({
  legacy: false,
  locale: 'en',
  fallbackLocale: 'en',
  pluralRules: { ru: ruPlural },
  messages: {
    en,
    ru,
  },
})

export default i18n
