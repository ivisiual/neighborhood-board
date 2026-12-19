<script setup lang="ts">
defineProps<{ name: 'menu' | 'dash' | 'stats' | 'shield' | 'order' | 'ledger' | 'people' | 'message' | 'book' | 'catalog' | 'sliders' | 'log' }>()

const paths = {
  menu: 'M4 7h16M4 12h16M4 17h16',
  dash: 'M4 4h7v7H4zM13 4h7v5h-7zM13 12h7v8h-7zM4 14h7v6H4z',
  stats: 'M4 19V5M4 19h16M8 16v-5M12 16V8M16 16v-7',
  order: 'M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6',
  ledger: 'M4 4h16v16H4zM4 9h16M10 9v11M4 14h16',
  people: 'M15 20v-2a5 5 0 0 0-10 0v2M10 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM16 5a4 4 0 0 1 0 7M17 14a5 5 0 0 1 3 5',
  message: 'M4 4h16v13H9l-5 4zM8 8h8M8 12h5',
  book: 'M3 5c3-1 6-1 9 1 3-2 6-2 9-1v14c-3-1-6-1-9 1-3-2-6-2-9-1zM12 6v14',
  catalog: 'M5 3h14v18H5zM3 7h4M3 12h4M3 17h4M10 7h6M10 11h5',
  sliders: 'M3 7h5m4 0h9M3 17h10m4 0h4M8 4h4v6H8zM13 14h4v6h-4z',
  log: 'M5 3h14v18H5zM8 7h8M8 11h8M8 15h5',
  shield: 'M12 3.5l7 3v5.2c0 4.2-2.8 7.2-7 8.8c-4.2-1.6-7-4.6-7-8.8V6.5zM9 12l2 2 4-4',
}
</script>

<template>
  <svg class="shell-icon" viewBox="0 0 24 24" aria-hidden="true">
    <path :d="paths[name]" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" />
  </svg>
</template>
