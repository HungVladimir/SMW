<template>
  <span class="loading-indicator">
    <span class="spinner" aria-hidden="true"></span>
    <slot />
  </span>
</template>

<style scoped>
.loading-indicator {
  display: inline-flex;
  align-items: center;
  gap: 0.5em;
  min-width: 0;
  vertical-align: middle;
}

.spinner {
  box-sizing: border-box;
  flex: 0 0 auto;
  width: 1em;
  height: 1em;
  border: 2px solid color-mix(in srgb, currentColor 24%, transparent);
  border-top-color: currentColor;
  border-radius: 50%;
  animation: loading-spin 0.75s linear infinite;
}

@media (prefers-reduced-motion: reduce) {
  .spinner {
    animation-duration: 1.5s;
  }
}

@keyframes loading-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
