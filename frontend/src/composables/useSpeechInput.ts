import { onScopeDispose, ref, type Ref } from 'vue'

// Minimal surface of the Web Speech API; it is not in lib.dom and only some
// browsers have it, so the mic button is shown only when `supported` is true.
interface Recognition {
  lang: string
  interimResults: boolean
  continuous: boolean
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null
  onend: (() => void) | null
  onerror: (() => void) | null
  start(): void
  stop(): void
}
type RecognitionCtor = new () => Recognition

function recognitionCtor(): RecognitionCtor | null {
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor }
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null
}

const LANG_TAGS: Record<string, string> = { ru: 'ru-RU', en: 'en-US' }

export function useSpeechInput(locale: Ref<string>, onText: (text: string) => void) {
  const supported = recognitionCtor() !== null
  const listening = ref(false)
  let recognition: Recognition | null = null

  function stop() {
    recognition?.stop()
  }

  function toggle() {
    if (listening.value) return stop()
    const Ctor = recognitionCtor()
    if (!Ctor) return
    recognition = new Ctor()
    recognition.lang = LANG_TAGS[locale.value] ?? locale.value
    recognition.interimResults = false
    recognition.continuous = false
    recognition.onresult = (event) => {
      const text = Array.from(event.results, (result) => result[0]?.transcript ?? '').join(' ').trim()
      if (text) onText(text)
    }
    recognition.onend = () => { listening.value = false }
    recognition.onerror = () => { listening.value = false }
    try {
      recognition.start()
      listening.value = true
    } catch {
      listening.value = false
    }
  }

  onScopeDispose(stop)

  return { supported, listening, toggle }
}
