import { Navigate, Route, Routes } from 'react-router-dom'
import RoleGuard from './session/RoleGuard.jsx'
import SignIn from './screens/SignIn.jsx'
import Ask from './screens/Ask.jsx'

/** One route per screen, each behind the role guard that mirrors the
 *  server's (Spec §24). Step 4a builds sign-in and Ask; the other screens
 *  of the mockup arrive in step 4b. */
export default function App() {
  return (
    <Routes>
      <Route path="/sign-in" element={<SignIn />} />
      <Route
        path="/ask"
        element={
          <RoleGuard>
            <Ask />
          </RoleGuard>
        }
      />
      <Route path="*" element={<Navigate to="/ask" replace />} />
    </Routes>
  )
}
