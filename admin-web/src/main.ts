import { createApp } from 'vue'
import App from './App.vue'
import { router } from './router'
import { pageQuery } from './nav/items'
import { bindRouter } from './session/session'
import './metrics/window'
import './styles/admin.css'
import './styles/phone.css'

bindRouter(() => {
  const current = router.currentRoute.value
  if (current.name !== 'login') {
    const query = current.name === 'dictionaries' || current.name === 'knowledge' || current.name === 'ledger'
      ? { redirect: current.path, ...pageQuery(current.path, current.query) }
      : {}
    void router.replace({ name: 'login', query })
  }
})

createApp(App).use(router).mount('#app')
