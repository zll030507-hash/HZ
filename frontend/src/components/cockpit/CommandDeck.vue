<!-- 区 3：机构作战主控舱。未选中线索时显示"全盘看板"，选中后滑入"单客攻单"；Esc 返回 -->
<script setup>
import { onBeforeUnmount, onMounted } from 'vue'
import { useLeadStore } from '@/stores/leads'
import OverviewView from './overview/OverviewView.vue'
import LeadDetail from './detail/LeadDetail.vue'

const store = useLeadStore()
const onKey = (e) => { if (e.key === 'Escape') store.clear() }
onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <div class="dot-grid relative h-full min-h-0 overflow-hidden p-4 text-deck-100">
    <!-- KeepAlive：返回全盘看板时不重新播放数字滚动等加载动画 -->
    <Transition name="deck" mode="out-in">
      <KeepAlive>
        <LeadDetail v-if="store.selected" key="detail" :lead="store.selected" :detail="store.selectedDetail" />
        <OverviewView v-else key="overview" />
      </KeepAlive>
    </Transition>
  </div>
</template>

<style scoped>
.deck-enter-active, .deck-leave-active { transition: opacity 0.3s ease, transform 0.3s ease; }
.deck-enter-from { opacity: 0; transform: translateX(28px); }
.deck-leave-to { opacity: 0; transform: translateX(-28px); }
</style>
