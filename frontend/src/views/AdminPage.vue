<!-- /admin：知识库管理后台单独全屏（教务日常使用）。演示时也可以从演示页 / 驾驶舱右侧的"知识库管理"进入 -->
<script setup>
import AdminConsole from '@/components/admin/AdminConsole.vue'
</script>

<template>
  <div class="stage-bg relative h-screen overflow-hidden">
    <AdminConsole class="mx-auto max-w-6xl" />
  </div>
</template>
