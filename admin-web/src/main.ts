import { createApp } from 'vue'
import App from './App.vue'
import { router } from './router'
import { dictionaryQuery } from './nav/items'
import { bindRouter } from './session/session'
import './metrics/window'
import './styles/admin.css'

bindRouter(() => {
  const current = router.currentRoute.value
  if (current.name !== 'login') {
    const query = current.name === 'dictionaries' || current.name === 'knowledge'
      ? { redirect: current.path, ...dictionaryQuery(current.path, current.query.type) }
      : {}
    void router.replace({ name: 'login', query })
  }
})

createApp(App).use(router).mount('#app')
