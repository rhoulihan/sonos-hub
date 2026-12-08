import { mount } from 'svelte'
import './app.css'
import App from './App.svelte'
import { install, registerWorker } from './lib/install.svelte.js'

// Before the app: the browser may offer to install it (INSTALL) before Settings is open.
install.start(window)
registerWorker(window)

mount(App, { target: document.getElementById('app') })
