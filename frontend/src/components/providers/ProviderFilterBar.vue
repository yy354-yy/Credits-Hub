<script setup lang="ts">
import AppIcon from '@/components/AppIcon.vue'

const props = defineProps<{
  q: string
  binding: string
  region: string
  forwardable: string
  regions: { value: string; label: string }[]
  total: number
  resultCount: number
}>()

const emit = defineEmits<{
  'update:q': [value: string]
  'update:binding': [value: string]
  'update:region': [value: string]
  'update:forwardable': [value: string]
  clear: []
}>()

const hasFilters = () =>
  Boolean(
    props.q.trim() ||
      props.binding !== 'all' ||
      props.region !== 'all' ||
      props.forwardable !== 'all',
  )
</script>

<template>
  <div class="catalog-toolbar" role="search">
    <label class="catalog-search">
      <AppIcon name="search" :size="16" />
      <span class="sr-only">搜索供应商</span>
      <input
        class="input catalog-search__input"
        type="search"
        :value="q"
        placeholder="搜索名称 / 标识"
        autocomplete="off"
        spellcheck="false"
        @input="emit('update:q', ($event.target as HTMLInputElement).value)"
      />
    </label>

    <label class="catalog-select">
      <span class="sr-only">绑定状态</span>
      <select class="select" :value="binding" @change="emit('update:binding', ($event.target as HTMLSelectElement).value)">
        <option value="all">全部绑定状态</option>
        <option value="has">已绑定</option>
        <option value="none">待绑定</option>
        <option value="attention">需处理</option>
      </select>
    </label>

    <label class="catalog-select">
      <span class="sr-only">分类</span>
      <select class="select" :value="forwardable" @change="emit('update:forwardable', ($event.target as HTMLSelectElement).value)">
        <option value="all">全部分类</option>
        <option value="only">可转发</option>
      </select>
    </label>

    <label class="catalog-select">
      <span class="sr-only">区域</span>
      <select class="select" :value="region" @change="emit('update:region', ($event.target as HTMLSelectElement).value)">
        <option value="all">全部区域</option>
        <option v-for="item in regions" :key="item.value" :value="item.value">{{ item.label }}</option>
      </select>
    </label>

    <button v-if="hasFilters()" class="btn btn--sm catalog-clear" type="button" @click="emit('clear')">
      <AppIcon name="x" :size="13" />
      清除筛选
    </button>

    <p class="catalog-count small muted" aria-live="polite">
      <template v-if="resultCount === total">共 {{ total }} 个平台</template>
      <template v-else>筛选出 {{ resultCount }} / {{ total }} 个平台</template>
    </p>
  </div>
</template>

<style scoped>
.catalog-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.catalog-search {
  position: relative;
  display: flex;
  align-items: center;
  flex: 1 1 260px;
  min-width: 200px;
  max-width: 420px;
  color: var(--muted);
}

.catalog-search .icon {
  position: absolute;
  left: 12px;
  pointer-events: none;
}

.catalog-search__input {
  width: 100%;
  padding-left: 36px;
}

.catalog-select {
  flex: none;
}

.catalog-select .select {
  min-width: 138px;
}

.catalog-clear {
  flex: none;
}

.catalog-count {
  flex: 1 1 100%;
  margin: 0;
}

@media (min-width: 768px) {
  .catalog-count {
    flex: 0 0 auto;
    margin-left: auto;
  }
}

@media (max-width: 767px) {
  .catalog-search,
  .catalog-select {
    flex: 1 1 100%;
    max-width: none;
  }

  .catalog-select .select {
    width: 100%;
  }
}
</style>
