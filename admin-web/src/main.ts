import { createApp } from 'vue'
import App from './App.vue'
import { router } from './router'
import { bindRouter } from './session/session'
import './metrics/window'
import './styles/admin.css'

bindRouter(() => {
  if (router.currentRoute.value.name !== 'login') void router.replace({ name: 'login' })
})

createApp(App).use(router).mount('#app')
