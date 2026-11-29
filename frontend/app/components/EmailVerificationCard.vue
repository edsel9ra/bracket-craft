<script setup lang="ts">
import Surface from '~/components/ui/Surface.vue';

defineProps<{ title: string }>();
</script>

<template>
  <main id="main-content" class="verification-shell">
    <Surface as="section" class="verification-card">
      <p class="verification-brand">Bracket Craft</p>
      <h1>{{ title }}</h1>
      <slot />
    </Surface>
  </main>
</template>

<style scoped>
.verification-shell {
  display: grid;
  place-items: center;
  min-height: 100vh;
  padding: var(--space-8) var(--space-4);
  background: radial-gradient(ellipse at top left, color-mix(in srgb, var(--color-accent) 10%, transparent), transparent 32rem), var(--color-canvas);
}
.verification-card { display: grid; gap: var(--space-4); width: min(100%, 32rem); box-shadow: var(--shadow-deep); }
.verification-brand { margin: 0; color: var(--color-accent); font-size: var(--text-xs); font-weight: var(--weight-lg); text-transform: uppercase; }
h1 { margin: 0; font-size: var(--text-xl); }
.verification-card :slotted(p) { margin: 0; }
.verification-card :slotted(a) { justify-self: start; }
.verification-card :slotted([role='alert']) { color: var(--color-danger); }
</style>
