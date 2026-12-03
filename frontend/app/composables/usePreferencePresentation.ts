import type { Ref } from 'vue';
import type { AccountPreferences } from '~/utils/accountPreferences';

const documents = new WeakMap<object, {
  publicView: Ref<boolean>;
  saved: Ref<AccountPreferences | null>;
}>();

export function usePreferencePresentation() {
  const app = useNuxtApp();
  let presentation = documents.get(app);
  if (!presentation) {
    presentation = { publicView: ref(true), saved: shallowRef(null) };
    documents.set(app, presentation);
  }
  const { publicView, saved } = presentation;
  return { publicView, saved, effectiveAccount: computed(() => publicView.value ? null : saved.value) };
}
