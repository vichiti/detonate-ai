import { createPinia } from 'pinia'
import { createApp } from 'vue'
import App from './App.vue'
import { makeI18n } from './i18n/index.js'
import './style.css'

const i18n = makeI18n()
document.documentElement.lang = i18n.global.locale.value

createApp(App).use(createPinia()).use(i18n).mount('#app')
