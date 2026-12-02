<script setup lang="ts">
import Button from '~/components/ui/Button.vue';
import Surface from '~/components/ui/Surface.vue';
import FormField from '~/components/ui/FormField.vue';
import { googleErrorKey } from '~/utils/googleAuth';
import { microsoftErrorKey } from '~/utils/microsoftAuth';
import { currentPasswordError, newPasswordError } from '~/utils/passwordRecovery';
import { totpDestination } from '~/utils/totp';

const auth = useAuthStore();
const microsoft = useMicrosoft();
const route = useRoute();
const loginLanding = useLoginLanding();
const { t } = useI18n();
const isRegister = ref(route.query.mode === 'register');
const email = ref('');
const password = ref('');
const formTouched = ref(false);
const emailError = computed(() => formTouched.value && !email.value.trim() ? t('validation.required') : (formTouched.value && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.value.trim()) ? t('validation.email') : null));
const passwordError = computed(() => {
  if (!formTouched.value) return null;
  const invalid = isRegister.value ? newPasswordError(password.value) : currentPasswordError(password.value);
  return invalid ? t(invalid.key, 'params' in invalid ? invalid.params : undefined) : null;
});
const fullName = ref('');
const organizationName = ref('');
const organizationSlug = ref('');

// RF-1: la opción de Google solo se muestra si el servidor la tiene configurada.
// Se consulta durante el renderizado en servidor para no parpadear.
const { data: googleEnabled } = await useAsyncData(
  'auth-google-status',
  () => auth.googleStatus(),
  { default: () => false },
);
const googlePending = ref(false);
const { data: microsoftEnabled } = await useAsyncData('auth-microsoft-status', microsoft.status, { default: () => false });
const microsoftPending = ref(false);
const microsoftError = ref<string | null>(null);
const googleError = ref<string | null>(null);
const googleStatusId = 'google-status';

const queryError = computed(() => {
  const raw = route.query.error;
  return typeof raw === 'string' && raw
    ? t(raw.startsWith('MICROSOFT_') ? microsoftErrorKey(raw) : googleErrorKey(raw)) : null;
});

/**
 * Solo se reenvía un `redirect` interno y presente: si falta, el backend aplica
 * su destino por defecto (`/organization` sin organización, `/workspace` con
 * ella) en vez de forzar `/workspace`.
 */
const requestedDestination = computed(() => totpDestination(route.query.redirect));

// Spec 039: tras recuperar la contraseña se vuelve aquí con un aviso fijo.
const passwordResetNotice = computed(() => route.query.notice === 'password-reset');

const needsOrganization = computed(() => Boolean(auth.userId && !auth.organizationId));

function failureCode(cause: unknown): string | null {
  const data = (cause as { data?: { code?: unknown } } | undefined)?.data;
  return typeof data?.code === 'string' ? data.code : null;
}

function normalizeOrganizationSlug(value: string): string {
  return value
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9-]+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 100);
}

function onOrganizationSlugInput(event: Event) {
  const input = event.target as HTMLInputElement;
  organizationSlug.value = normalizeOrganizationSlug(input.value);
}

useHead(() => ({
  title: isRegister.value ? `${t('auth.newOrganization')} | Bracket Craft` : `${t('common.login')} | Bracket Craft`,
}));

async function startGoogle() {
  if (googlePending.value) return;
  googlePending.value = true;
  googleError.value = null;
  try {
    const authorizationUrl = await auth.startGoogleAuthorization('login', requestedDestination.value || null);
    window.location.assign(authorizationUrl);
  } catch (cause) {
    googleError.value = t(googleErrorKey(failureCode(cause)));
    googlePending.value = false;
  }
}

async function startMicrosoft() {
  if (microsoftPending.value || googlePending.value) return;
  microsoftPending.value = true;
  microsoftError.value = null;
  try {
    window.location.assign(await microsoft.start('login', requestedDestination.value));
  } catch (cause) {
    microsoftError.value = microsoftErrorKey(cause);
    microsoftPending.value = false;
  }
}

async function submit() {
  formTouched.value = true;
  if (emailError.value || passwordError.value) return;
  try {
    if (isRegister.value) {
      await auth.register({
        email: email.value,
        password: password.value,
        full_name: fullName.value,
        organization_name: organizationName.value,
        organization_slug: normalizeOrganizationSlug(organizationSlug.value),
      });
    } else {
      const result = await auth.login(email.value, password.value);
      if ('next' in result) {
        password.value = '';
        const redirect = requestedDestination.value;
        await navigateTo({ path: '/auth/totp', query: redirect ? { redirect } : {} });
        return;
      }
    }
  } catch {
    return;
  }

  const landing = await loginLanding(requestedDestination.value);
  if (landing) await navigateTo(landing);
  else auth.error = t('auth.noActiveOrganization');
}
</script>

<template>
  <main id="main-content" class="auth-shell">
    <Surface as="section" class="auth-card">
      <NuxtLink to="/" class="auth-brand">BRACKET CRAFT</NuxtLink>
       <p class="eyebrow">{{ isRegister ? t('auth.newOrganization') : t('auth.workspaceAccess') }}</p>
       <h1>{{ isRegister ? t('auth.registerHeadline') : t('auth.loginHeadline') }}</h1>
       <p class="auth-copy">
         {{ isRegister ? t('auth.registerCopy') : t('auth.loginCopy') }}
      </p>

      <p v-if="passwordResetNotice" class="form-notice" role="status">{{ t('password.reset.done') }}</p>

      <div v-if="googleEnabled" class="google-access">
        <button
          class="button-secondary auth-secondary-action google-button"
          type="button"
          :disabled="googlePending || microsoftPending"
          :aria-busy="googlePending ? 'true' : 'false'"
          @click="startGoogle"
        >
          {{ googlePending ? t('google.waiting') : t('google.continue') }}
        </button>
        <p id="google-status" class="google-status" role="status" aria-live="polite">
          {{ googlePending ? t('google.waiting') : '' }}
        </p>
      </div>
      <Button v-if="microsoftEnabled" variant="secondary" :busy="microsoftPending" :disabled="googlePending" @click="startMicrosoft">
        {{ t('microsoft.continue') }}
      </Button>
      <p v-if="microsoftError" class="form-error" role="alert">{{ t(microsoftError) }}</p>

      <form class="auth-form" :aria-busy="auth.loading" novalidate @submit.prevent="submit">
        <FormField :label="t('auth.email')" :error="emailError || auth.error" for-id="auth-email">
          <template #default="{ id, ariaDescribedby, ariaInvalid }">
            <input
              :id="id"
              v-model="email"
              type="email"
              autocomplete="email"
              :aria-describedby="ariaDescribedby"
              :aria-invalid="ariaInvalid ? true : undefined"
              required
            />
          </template>
        </FormField>
        <FormField :label="t('auth.password')" :error="passwordError || auth.error" for-id="auth-password">
          <template #default="{ id, ariaDescribedby, ariaInvalid }">
            <input
              :id="id"
              v-model="password"
              type="password"
              :autocomplete="isRegister ? 'new-password' : 'current-password'"
              :minlength="isRegister ? 8 : 1"
              :aria-describedby="ariaDescribedby"
              :aria-invalid="ariaInvalid ? true : undefined"
              required
            />
          </template>
        </FormField>
        <Transition name="panel-reveal" mode="out-in">
          <div v-if="isRegister" key="register-fields" class="register-fields">
            <label>
               {{ t('auth.fullName') }}
              <input v-model="fullName" type="text" autocomplete="name" minlength="2" required />
            </label>
            <label>
               {{ t('auth.organizationName') }}
              <input v-model="organizationName" type="text" minlength="2" required />
            </label>
            <label>
               {{ t('auth.organizationSlug') }}
              <input
                id="organization-slug"
                v-model="organizationSlug"
                @input="onOrganizationSlugInput"
                type="text"
                pattern="[a-z0-9\-]+"
                minlength="2"
                maxlength="100"
                autocomplete="off"
                autocapitalize="none"
                spellcheck="false"
                aria-describedby="organization-slug-help"
                required
              />
              <small id="organization-slug-help" class="field-help">
                 {{ t('auth.slugHelp') }}
              </small>
            </label>
          </div>
        </Transition>
        <NuxtLink v-if="!isRegister" to="/password/forgot" class="forgot-link">{{ t('password.forgotLink') }}</NuxtLink>
        <div v-if="queryError || googleError || auth.error" id="auth-error" class="field-error" role="alert">
          {{ queryError || googleError || auth.error }}
        </div>
        <Button variant="primary" class="button-primary" type="submit" :disabled="auth.loading">
           {{ auth.loading ? t('common.processing') : isRegister ? t('auth.createAccount') : t('auth.login') }}
        </Button>
      </form>

       <div class="auth-secondary-actions">
         <Button as="NuxtLink" variant="secondary" v-if="needsOrganization" to="/organization" class="button-secondary auth-secondary-action">
            {{ t('organization.create') }}
         </Button>
         <Button v-if="needsOrganization" as="NuxtLink" variant="secondary" to="/account/email" class="button-secondary auth-secondary-action">
            {{ t('emailVerification.title') }}
         </Button>
         <Button v-if="needsOrganization" as="NuxtLink" variant="secondary" to="/account/totp" class="button-secondary auth-secondary-action">
            {{ t('totp.account') }}
         </Button>
         <Button variant="secondary" class="button-secondary auth-secondary-action mode-toggle" type="button" @click="isRegister = !isRegister; auth.error = null">
            {{ isRegister ? t('auth.haveAccount') : t('auth.createNewAccount') }}
         </Button>
         <Button as="NuxtLink" variant="secondary" to="/" class="button-secondary auth-secondary-action back-link">{{ t('auth.backHome') }}</Button>
       </div>
    </Surface>
  </main>
</template>

<style scoped>
/* RF-006/VI-1: el titular conserva su escala fluida para mantener la composición del formulario. */
.auth-shell { position: relative; min-height: 100vh; display: grid; place-items: center; overflow: hidden; padding: var(--space-6); background: radial-gradient(circle at 20% 0%, color-mix(in srgb, var(--color-accent) 10%, transparent), transparent 32rem), var(--color-canvas); }
.auth-shell::before, .auth-shell::after { position: absolute; border: 1px solid color-mix(in srgb, var(--color-accent) 12%, transparent); border-radius: 50%; content: ''; pointer-events: none; }
.auth-shell::before { width: 38rem; height: 38rem; right: -20rem; top: -18rem; }
.auth-shell::after { width: 20rem; height: 20rem; left: -12rem; bottom: -10rem; background: color-mix(in srgb, var(--color-accent) 3%, transparent); }
.auth-card { position: relative; z-index: 1; width: min(100%, 500px); padding: var(--space-8); border: 1px solid var(--color-line); border-radius: var(--radius-xl); background: linear-gradient(145deg, color-mix(in srgb, var(--color-surface-raised) 96%, transparent), color-mix(in srgb, var(--color-surface) 98%, transparent)); box-shadow: var(--shadow-deep); }
.auth-brand { color: var(--color-ink); font-size: var(--text-xs); font-weight: 900; letter-spacing: 0.16em; text-decoration: none; }
.auth-brand:hover { color: var(--color-accent); }
.eyebrow { margin: var(--space-9) 0 var(--space-3); color: var(--color-accent); font-size: var(--text-xs); font-weight: 800; letter-spacing: 0.16em; text-transform: uppercase; }
h1 { margin: 0; font-size: clamp(2.4rem, 8vw, 4.6rem); line-height: 0.95; letter-spacing: -0.07em; }
.auth-copy { color: var(--color-muted); line-height: 1.6; }
.auth-form { display: grid; gap: var(--space-4); margin-top: var(--space-6); }
.google-access { display: grid; gap: var(--space-1); margin-top: var(--space-6); }
.google-button { width: 100%; justify-content: center; min-height: 46px; font-size: var(--text-md); }
.google-status { min-height: 1.1rem; margin: 0; color: var(--color-muted); font-size: var(--text-xs); }
.register-fields { display: grid; gap: var(--space-4); }
label { display: grid; gap: var(--space-2); color: var(--color-muted); font-size: var(--text-sm); }
input { width: 100%; padding: var(--space-3) var(--space-4); border: 1px solid var(--color-line); border-radius: var(--radius-sm); background: color-mix(in srgb, var(--color-canvas) 72%, transparent); color: var(--color-ink); }
input:hover { border-color: var(--color-muted); }
input:focus { border-color: var(--color-accent); box-shadow: 0 0 0 4px var(--accent-glow); }
.field-help { color: var(--color-muted); font-size: var(--text-xs); line-height: 1.4; }
button[type='submit'] { justify-content: center; margin-top: var(--space-2); min-height: 46px; }
button:disabled { cursor: wait; opacity: 0.6; }
.form-error { padding: var(--space-3); border: 1px solid var(--color-danger-border); border-radius: var(--radius-sm); background: color-mix(in srgb, var(--color-danger-border) 10%, transparent); color: var(--color-danger); font-size: var(--text-md); }
 .auth-secondary-actions { display: grid; gap: var(--space-2); margin-top: var(--space-4); }
 .auth-secondary-action { width: 100%; justify-content: center; min-height: 44px; font-size: var(--text-md); }
 .back-link { text-decoration: none; }
.forgot-link { justify-self: end; color: var(--color-muted); font-size: var(--text-sm); text-decoration: underline; }
.forgot-link:hover { color: var(--color-accent); }
.form-notice { margin-top: var(--space-5); padding: var(--space-3); border: 1px solid color-mix(in srgb, var(--color-accent) 35%, transparent); border-radius: var(--radius-sm); background: color-mix(in srgb, var(--color-accent) 8%, transparent); color: var(--color-ink); font-size: var(--text-md); line-height: 1.6; }
@media (max-width: 760px) { .auth-card { padding: var(--space-6); } }
:root[data-theme="light"] button:disabled { opacity: 1; }
@media (prefers-color-scheme: light) {
  :root[data-theme="system"] button:disabled { opacity: 1; }
}
</style>
