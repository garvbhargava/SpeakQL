import { Navigate, Route, Routes } from 'react-router-dom'
import RoleGuard from './session/RoleGuard.jsx'
import SignIn from './screens/SignIn.jsx'
import SignUp from './screens/SignUp.jsx'
import Waiting from './screens/Waiting.jsx'
import Ask from './screens/Ask.jsx'
import Databases from './screens/Databases.jsx'
import People from './screens/People.jsx'
import Merges from './screens/Merges.jsx'

/** One route per screen, each behind the role guard that mirrors the
 *  server's (Spec §24). Step 4b adds the mockup's other screens, in the
 *  order of the §14.2 demo. */
export default function App() {
  return (
    <Routes>
      <Route path="/sign-in" element={<SignIn />} />
      <Route path="/sign-up" element={<SignUp />} />
      {/* The link in an invitation email (backend app/mailer.py). */}
      <Route path="/join" element={<SignUp invitation />} />
      <Route path="/waiting" element={<Waiting />} />
      <Route
        path="/ask"
        element={
          <RoleGuard>
            <Ask />
          </RoleGuard>
        }
      />
      <Route
        path="/databases"
        element={
          <RoleGuard role="owner">
            <Databases />
          </RoleGuard>
        }
      />
      <Route
        path="/people"
        element={
          <RoleGuard role="owner">
            <People />
          </RoleGuard>
        }
      />
      <Route
        path="/merges"
        element={
          <RoleGuard>
            <Merges />
          </RoleGuard>
        }
      />
      <Route path="*" element={<Navigate to="/ask" replace />} />
    </Routes>
  )
}
