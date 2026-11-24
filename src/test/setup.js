// Shared by every test file (vite.config.js `test.setupFiles`).
import { afterEach } from 'vitest'
import { cleanup } from '@testing-library/react'

afterEach(() => {
  cleanup()
  try {
    sessionStorage.clear()
  } catch {
    /* jsdom always has it; nothing to do otherwise */
  }
})
