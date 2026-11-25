/**
 * Session in context; everything else local to the screen (Spec §24).
 *
 * There is very little global state in this product: who you are, which
 * connection you are asking about, how deep the answer is (the persona) and
 * which way the ground faces. Inventing a store for that would be the
 * largest unnecessary decision available, so this is a context and nothing
 * more.
 *
 * Identity is GET /api/auth/me: {person, organisation, grants[], persona}
 * (§10.1). The organisation and the connection a question runs on are the
 * server's to check (§4.3); the choice here is only which of the person's
 * own connections to ask.
 */

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import api from '../api'
import { whenSessionLost } from '../api/http.js'

const SessionContext = createContext(null)

const THEME_KEY = 'speakql.theme'

export function SessionProvider({ children }) {
  const [me, setMe] = useState(null)
  const [connections, setConnections] = useState([])
  const [connectionId, setConnectionId] = useState(null)
  const [chosenPersona, setChosenPersona] = useState(null)
  const [loading, setLoading] = useState(true)
  const [theme, setTheme] = useState(readTheme)

  // The ground turns over here and nowhere else: one attribute on <html>,
  // re-valuing the theme's tokens. No component knows which one is on.
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    try {
      localStorage.setItem(THEME_KEY, theme)
    } catch {
      /* a remembered theme is a convenience, not a requirement */
    }
  }, [theme])

  const forget = useCallback(() => {
    setMe(null)
    setConnections([])
    setConnectionId(null)
    setChosenPersona(null)
  }, [])

  const signOut = useCallback(async () => {
    try {
      await api.auth.logout()
    } finally {
      forget()
    }
  }, [forget])

  // A token that died mid-conversation reaches the router once, from here,
  // rather than from each screen discovering it separately.
  useEffect(() => whenSessionLost(forget), [forget])

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const who = await api.auth.me()
      // A pending member (§3.4: joined by domain, waiting for the owner's
      // approval) may read /me and nothing else, so nothing else is asked.
      const list = who.person.state === 'pending' ? [] : await api.connections.list()
      setMe(who)
      setConnections(list)
      setConnectionId((current) => (list.some((c) => c.id === current) ? current : (list[0]?.id ?? null)))
    } catch {
      // Not an error worth showing: it means nobody is signed in, which is
      // the normal state of the sign-in screen.
      forget()
    } finally {
      setLoading(false)
    }
  }, [forget])

  // After a database is registered or uploaded: the list again, without the
  // loading state, so the screen that asked keeps what it shows.
  const refreshConnections = useCallback(async () => {
    const list = await api.connections.list()
    setConnections(list)
    return list
  }, [])

  useEffect(() => {
    // No stored token means no round trip: the sign-in screen paints at once
    // instead of after a doomed request.
    if (!api.auth.session()) {
      setLoading(false)
      return
    }
    load()
  }, [load])

  const value = useMemo(() => {
    const connection = connections.find((c) => c.id === connectionId) ?? null
    // §3.6: persona is depth, never permission. A viewer grant is always
    // Readout and cannot change (test 69); otherwise the person's choice,
    // defaulting to what /me says.
    const personaLocked = connection?.db_role === 'viewer'
    const persona = personaLocked ? 'readout' : (chosenPersona ?? me?.persona ?? 'workbench')
    return {
      me,
      loading,
      signedIn: Boolean(me),
      pending: me?.person?.state === 'pending',
      person: me?.person ?? null,
      organisation: me?.organisation ?? null,
      isOwner: me?.person?.product_role === 'owner',
      connections,
      connection,
      connectionId,
      setConnectionId,
      persona,
      personaLocked,
      setPersona: setChosenPersona,
      afterSignIn: load,
      refreshConnections,
      signOut,
      theme,
      toggleTheme: () => setTheme((t) => (t === 'dark' ? 'light' : 'dark')),
    }
  }, [me, loading, connections, connectionId, chosenPersona, theme, load, refreshConnections, signOut])

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>
}

export function useSession() {
  const value = useContext(SessionContext)
  if (!value) throw new Error('useSession was called outside SessionProvider')
  return value
}

function readTheme() {
  try {
    const stored = localStorage.getItem(THEME_KEY)
    if (stored === 'dark' || stored === 'light') return stored
  } catch {
    /* fall through to the default */
  }
  // Dark by default (A8), and not because of the system setting: an analyst
  // holds this screen for an hour at a stretch reading figures off it (§3.1).
  return 'dark'
}
