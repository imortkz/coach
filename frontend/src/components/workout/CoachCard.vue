<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useCoachStore } from '@/stores/coach'
import { useSpeechInput } from '@/composables/useSpeechInput'

// The coach's tip or question. "rest" = full card on the rest screen (with the
// free-text answer); "tail" = compact line on the focus screen once the rest is over.
const props = defineProps<{ variant: 'rest' | 'tail' }>()

const { t, locale } = useI18n()
const coach = useCoachStore()

const compact = computed(() => props.variant === 'tail')
const message = computed(() => coach.tip)
const isQuestion = computed(() => message.value?.kind === 'question' && message.value.options.length > 0)
const answered = computed(() => coach.choice !== null || coach.userText !== null)
const chosen = computed(() => (coach.choice === null ? null : message.value?.options[coach.choice] ?? null))
// Prefill buttons under the coach's answer to a free-text reply (only options with an action).
const replyActions = computed(() =>
  (coach.coachReply?.options ?? [])
    .map((option, index) => ({ index, label: option.label, action: option.action }))
    .filter((item) => item.action?.type === 'prefill'),
)
const replyChosen = computed(() =>
  coach.replyChoice === null ? null : coach.coachReply?.options?.[coach.replyChoice] ?? null,
)
const thinkingOnly = computed(() => coach.thinking && !coach.showTip)

const draft = ref('')
const voice = useSpeechInput(locale, (text) => {
  draft.value = draft.value ? `${draft.value} ${text}` : text
})

function send() {
  const text = draft.value
  draft.value = ''
  void coach.replyText(text)
}
</script>

<template>
  <div v-if="thinkingOnly && !compact" data-testid="coach-thinking" class="flex items-center justify-center gap-2 h-5 text-xs text-coacht">
    <span class="w-1.5 h-1.5 rounded-full bg-coach animate-pulse" />
    {{ t('coach.thinking') }}
  </div>

  <!-- Same single line as "thinking", so nothing above or below moves -->
  <div
    v-else-if="coach.tipNote && !coach.showTip && !compact"
    data-testid="coach-note"
    :data-note="coach.tipNote"
    class="flex items-center justify-center h-5 text-xs text-mu"
  >
    {{ t(`coach.note_${coach.tipNote}`) }}
  </div>

  <!-- "On plan" line: quiet, no card, so a real tip still stands out; not repeated on the focus screen -->
  <p
    v-else-if="coach.showTip && message?.kind === 'ack' && !compact"
    data-testid="coach-ack"
    class="text-center text-[13px] leading-snug text-mu px-2"
  >
    {{ t('coach.ack_prefix') }}: {{ message.text }}
  </p>

  <div
    v-else-if="coach.showTip && message && message.kind !== 'ack'"
    data-testid="coach-card"
    :data-variant="variant"
    :class="[
      'w-full rounded-2xl bg-s1 border border-coach/40 text-tx',
      compact ? 'mt-3 px-3 py-2.5' : 'rounded-3xl p-4 shadow-[0_0_40px_color-mix(in_srgb,var(--color-coach)_15%,transparent)]',
    ]"
  >
    <div class="flex items-center justify-between gap-2">
      <div class="flex items-center gap-2 text-coacht text-xs font-semibold">
        <span class="w-5 h-5 rounded-full bg-coach/20 flex items-center justify-center text-[10px]">AI</span>
        {{ isQuestion ? t('coach.label_question') : t('coach.label') }}
      </div>
      <button
        type="button"
        data-testid="coach-hide"
        class="h-8 -mr-2 px-2 text-xs text-mu"
        :aria-label="t('coach.hide_aria')"
        @click="coach.dismissTip()"
      >
        {{ compact ? '✕' : t('coach.hide') }}
      </button>
    </div>

    <p
      data-testid="coach-text"
      :class="['leading-snug', compact ? 'mt-1 text-[13px] line-clamp-3' : 'mt-2 text-[15px]']"
    >
      {{ message.text }}
    </p>

    <!-- Two answers; the first one is the coach's suggestion -->
    <div v-if="isQuestion && !answered" :class="['grid grid-cols-2 gap-2', compact ? 'mt-2' : 'mt-3']">
      <button
        v-for="(option, index) in message.options"
        :key="index"
        type="button"
        :data-testid="`coach-option-${index}`"
        :class="[
          'rounded-xl font-semibold text-center px-2 leading-tight',
          compact ? 'min-h-10 text-xs' : 'min-h-11 text-sm',
          index === 0 ? 'bg-coach text-white dark:text-black' : 'bg-s3 text-tx',
        ]"
        @click="coach.replyOption(index)"
      >
        {{ option.label }}
      </button>
    </div>

    <p v-if="chosen" data-testid="coach-chosen" class="mt-2 text-sm text-coacht font-medium">
      ✓ {{ chosen.label }}<span v-if="chosen.action" class="text-mu font-normal"> · {{ t('coach.filled') }}</span>
    </p>

    <template v-if="coach.userText !== null">
      <p data-testid="coach-user-text" class="mt-2 text-sm text-mu">{{ t('coach.you') }}: {{ coach.userText }}</p>
      <p v-if="coach.coachReply" data-testid="coach-reply" class="mt-1 text-[15px] leading-snug">{{ coach.coachReply.text }}</p>
      <div v-if="replyActions.length && coach.replyChoice === null && !compact" class="mt-2 flex flex-wrap gap-2">
        <button
          v-for="item in replyActions"
          :key="item.index"
          type="button"
          :data-testid="`coach-reply-option-${item.index}`"
          class="min-h-10 rounded-xl bg-coach text-white dark:text-black font-semibold text-sm px-3"
          @click="coach.applyReplyOption(item.index)"
        >
          {{ item.label }}
        </button>
      </div>
      <p v-if="replyChosen" data-testid="coach-reply-chosen" class="mt-2 text-sm text-coacht font-medium">
        ✓ {{ replyChosen.label }}<span class="text-mu font-normal"> · {{ t('coach.filled') }}</span>
      </p>
    </template>

    <!-- Own words, typed or spoken -->
    <form
      v-if="isQuestion && !compact && !answered"
      class="flex items-center gap-2 mt-2"
      @submit.prevent="send"
    >
      <input
        v-model="draft"
        type="text"
        data-testid="coach-input"
        enterkeyhint="send"
        :placeholder="t('coach.reply_placeholder')"
        class="flex-1 min-w-0 h-11 rounded-xl bg-s2 px-3 text-sm text-tx placeholder:text-mu outline-none"
      />
      <button
        v-if="voice.supported"
        type="button"
        data-testid="coach-mic"
        :aria-pressed="voice.listening.value"
        :aria-label="voice.listening.value ? t('coach.voice_stop') : t('coach.voice')"
        :class="['w-11 h-11 shrink-0 rounded-xl flex items-center justify-center', voice.listening.value ? 'bg-coach text-white dark:text-black' : 'bg-s3 text-tx']"
        @click="voice.toggle()"
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
          <rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0014 0M12 18v3" />
        </svg>
      </button>
      <button
        v-if="draft.trim()"
        type="submit"
        data-testid="coach-send"
        :disabled="coach.replying"
        class="h-11 px-3 shrink-0 rounded-xl bg-coach text-white dark:text-black text-sm font-semibold disabled:opacity-60"
      >
        {{ t('coach.send') }}
      </button>
    </form>
  </div>
</template>
