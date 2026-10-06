import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
import { useCatalogStore } from './stores/catalog'
import './styles/main.css'

const pinia = createPinia()
createApp(App).use(pinia).use(router).mount('#app')
useCatalogStore(pinia).load()      // 先用快照渲染，接口返回后替换为数据库中的最新数据
