<template>
  <span class="user-avatar-root" :style="{ backgroundColor: displayBg }">
    <span
      class="user-avatar-fallback"
      :class="{ 'is-hidden': loaded && canRenderImage }"
    >
      {{ displayText }}
    </span>
    <img
      v-if="canRenderImage"
      :key="avatarUrl"
      :src="avatarUrl"
      :alt="name || ''"
      class="user-avatar-img"
      :class="{ 'is-loaded': loaded }"
      loading="lazy"
      decoding="async"
      @load="handleImageLoad"
      @error="handleImageError"
    />
    <button
      v-if="loaded && canRenderImage"
      type="button"
      class="user-avatar-preview-trigger"
      :aria-label="name ? t('avatarUi.openFor', { name }) : t('avatarUi.open')"
      aria-haspopup="dialog"
      @click.stop="openPreview"
    />
    <Teleport v-if="preview" to="body">
      <dialog
        ref="previewDialog"
        class="user-avatar-preview"
        :aria-label="t('avatarUi.title')"
        @click.self="closePreview"
        @cancel.prevent="closePreview"
        @close="clearPreview"
      >
        <div class="user-avatar-preview-content">
          <header class="user-avatar-preview-header">
            <h2>{{ preview.name || t("avatarUi.title") }}</h2>
            <button
              type="button"
              class="user-avatar-preview-close"
              :aria-label="t('avatarUi.close')"
              autofocus
              @click="closePreview"
            >
              <UiIcon name="close" aria-hidden="true" />
            </button>
          </header>
          <div class="user-avatar-preview-media">
            <img
              v-if="previewUrl"
              :key="previewUrl"
              :src="previewUrl"
              :alt="
                preview.name
                  ? t('avatarUi.titleFor', { name: preview.name })
                  : t('avatarUi.title')
              "
              decoding="async"
              @load="markPreviewLoaded"
              @error="tryNextPreviewSize"
            />
            <p v-if="!preview.loaded" role="status">
              <LoadingIndicator v-if="previewUrl">{{
                t("avatarUi.loading")
              }}</LoadingIndicator>
              <template v-else>{{ t("avatarUi.loadFailed") }}</template>
            </p>
          </div>
        </div>
      </dialog>
    </Teleport>
  </span>
</template>

<script setup>
import { t } from "@/i18n/index.js";
import { computed, nextTick, ref, watch } from "vue";
import UiIcon from "@/components/common/UiIcon.vue";
import LoadingIndicator from "@/components/common/LoadingIndicator.vue";
import {
  buildAvatarUrl,
  getAvatarColor,
  getAvatarInitials,
} from "@/utils/avatar.js";
import { hasAvatarFailed, markAvatarFailed } from "@/state/avatarState.js";

/** Hiển thị ảnh đại diện từ proxy theo email/idKnox và tự động fallback sang chữ viết tắt. */
const props = defineProps({
  name: { type: String, default: "" },
  email: { type: String, default: "" },
  size: { type: String, default: "org" },
  admin: Boolean,
  site: { type: String, default: "" },
  fallbackText: { type: String, default: undefined },
  fallbackBg: { type: String, default: "" },
  transparentFallback: { type: Boolean, default: false },
});

const loaded = ref(false);
const preview = ref(null);
const previewDialog = ref(null);
/** Chọn URL đang thử cho ảnh lớn. Danh sách chỉ được tạo khi người dùng bấm xem. */
const previewUrl = computed(
  () => preview.value?.urls[preview.value.index] || "",
);
/** Dùng cùng phạm vi cookie cho ảnh nhỏ và các kích thước xem trước. */
function resolveAvatarUrl(size) {
  return buildAvatarUrl(props.email, size, {
    admin: props.admin,
    site: props.site,
  });
}

/** Đọc URL ảnh thu nhỏ theo kích thước đang hiển thị. */
const avatarUrl = computed(() => resolveAvatarUrl(props.size));
const canRenderImage = computed(() =>
  Boolean(avatarUrl.value && !hasAvatarFailed(avatarUrl.value)),
);
const displayText = computed(() =>
  props.fallbackText !== undefined
    ? props.fallbackText
    : getAvatarInitials(props.name),
);
const displayBg = computed(() => {
  if (props.transparentFallback) return "transparent";
  return props.fallbackBg || getAvatarColor(props.name);
});

/** Đặt lại trạng thái đã tải khi chuyển sang người dùng hoặc kích thước ảnh khác. */
function resetLoadedState() {
  loaded.value = false;
  closePreview();
}

watch(avatarUrl, resetLoadedState);

/** Đánh dấu ảnh đã sẵn sàng để ẩn chữ viết tắt phía dưới. */
function handleImageLoad() {
  loaded.value = true;
}

/** Ghi nhớ URL lỗi vào RAM phiên và quay lại hiển thị chữ viết tắt. */
function handleImageError() {
  loaded.value = false;
  markAvatarFailed(avatarUrl.value);
}

/** Mở hộp thoại sau khi Vue gắn DOM. Thử ảnh lớn trước, rồi quay về ảnh thu nhỏ đã tải. */
async function openPreview() {
  if (preview.value || !loaded.value || !canRenderImage.value) return;
  const urls = [
    resolveAvatarUrl("org"),
    resolveAvatarUrl("xl"),
    resolveAvatarUrl("lg"),
    avatarUrl.value,
  ];
  preview.value = {
    name: props.name,
    urls: [...new Set(urls)],
    index: 0,
    loaded: false,
  };
  await nextTick();
  previewDialog.value?.showModal();
}

/** Ẩn thông báo tải sau khi biến thể đang xem đã sẵn sàng. */
function markPreviewLoaded() {
  if (preview.value) preview.value.loaded = true;
}

/** Một biến thể lớn có thể thiếu trên máy chủ. Thử URL kế tiếp mà không đổi ảnh thu nhỏ. */
function tryNextPreviewSize() {
  if (!preview.value) return;
  preview.value.loaded = false;
  preview.value.index += 1;
}

/** Đóng hộp thoại từ nút đóng, Escape, nền phía ngoài hoặc khi avatar đổi người. */
function closePreview() {
  if (previewDialog.value?.open) previewDialog.value.close();
  clearPreview();
}

/** Gỡ hộp thoại và ảnh khi đóng, kể cả khi trình duyệt đóng hộp thoại trực tiếp. */
function clearPreview() {
  preview.value = null;
}
</script>

<style scoped>
:where(.user-avatar-root) {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  border-radius: 50%;
  overflow: hidden;
  user-select: none;
}

.user-avatar-fallback {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  line-height: 1;
}

.user-avatar-fallback.is-hidden {
  opacity: 0;
}

.user-avatar-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  opacity: 0;
  transition: opacity 0.16s ease;
}

.user-avatar-img.is-loaded {
  opacity: 1;
}

.user-avatar-preview-trigger {
  position: absolute;
  inset: 0;
  z-index: 1;
  cursor: zoom-in;
  border: 0;
  border-radius: inherit;
  padding: 0;
  background: transparent;
}

.user-avatar-preview-trigger:focus-visible {
  outline: 2px solid #fff;
  outline-offset: -3px;
  box-shadow: inset 0 0 0 4px #1d4ed8;
}

.user-avatar-preview {
  position: fixed;
  inset: 0;
  margin: auto;
  width: min(42rem, calc(100% - 2rem));
  max-width: none;
  max-height: calc(100% - 2rem);
  padding: 0;
  overflow: auto;
  border: 1px solid #3b465a;
  border-radius: 1rem;
  background: #182131;
  color: #fff;
  box-shadow: 0 20px 60px #0a101a80;
}

.user-avatar-preview::backdrop {
  background: #0a101ac9;
}

.user-avatar-preview-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 0.75rem 1rem;
}

.user-avatar-preview-header h2 {
  overflow-wrap: anywhere;
  margin: 0;
  font-size: 1rem;
  font-weight: 600;
}

.user-avatar-preview-close {
  display: grid;
  flex: 0 0 2.5rem;
  place-items: center;
  width: 2.5rem;
  height: 2.5rem;
  border: 0;
  border-radius: 0.5rem;
  background: #2b384e;
  color: inherit;
  cursor: pointer;
}

.user-avatar-preview-close:hover {
  background: #3b4c66;
}

.user-avatar-preview-close:focus-visible {
  outline: 2px solid #93c5fd;
  outline-offset: 2px;
}

.user-avatar-preview-media {
  display: grid;
  place-items: center;
  min-height: 9rem;
  padding: 0.75rem 1rem 1rem;
  background: #101725;
}

.user-avatar-preview-media img {
  display: block;
  max-width: 100%;
  max-height: 70vh;
  object-fit: contain;
  border-radius: 0.5rem;
}

.user-avatar-preview-media p {
  margin: 0.5rem 0 0;
  color: #d1d9e8;
}
</style>
