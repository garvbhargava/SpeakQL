/**
 * The one import every screen makes.
 *
 *     import api from '../api'
 *     const people = await api.org.people()
 *
 * It is the live API and nothing else (v6.1 change list A5). The mock in
 * api/mock.js is imported only by test files, so it is never in the built
 * application, and no screen can show data written into the code.
 */

import * as live from './live.js'

const api = {
  auth: live.auth,
  org: live.org,
  connections: live.connections,
  datasets: live.datasets,
  ask: live.ask,
  corrections: live.corrections,
  meta: live.meta,
}

export default api
