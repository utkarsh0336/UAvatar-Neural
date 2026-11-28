import { Navigate, Route, Routes } from 'react-router-dom'
import { AppShell } from './components/AppShell'
import Login from './pages/Login'
import VideoPicker from './pages/VideoPicker'
import VoiceSetup from './pages/VoiceSetup'
import Builder from './pages/Builder'
import VoiceSession from './pages/VoiceSession'
import VideoSession from './pages/VideoSession'
import { ForgotPassword, Register, ResetPassword, VerifyEmail } from './pages/AuthPages'
import { AuthProvider, RequireAuth } from './lib/auth'
import Profile from './pages/Profile'
import Conversations, { ConversationView } from './pages/Conversations'
import { Dashboard, Help, NotFound, Notifications } from './pages/Simple'

// Routes follow docs_web/SCREEN_MAPPING_UI.md. Everything inside the shell needs a signed-in user.
export default function App() {
  return (
    <AuthProvider>
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/verify-email" element={<VerifyEmail />} />
      <Route path="/forgot-password" element={<ForgotPassword />} />
      <Route path="/reset-password" element={<ResetPassword />} />
      <Route element={<RequireAuth><AppShell /></RequireAuth>}>
        <Route path="/" element={<Navigate to="/dashboard" replace />} />
        <Route path="/dashboard" element={<Dashboard />} />
        <Route path="/video" element={<VideoPicker />} />
        <Route path="/video/session/:id" element={<VideoSession />} />
        <Route path="/voice" element={<VoiceSetup />} />
        <Route path="/voice/session/:id" element={<VoiceSession />} />
        <Route path="/conversations" element={<Conversations />} />
        <Route path="/conversations/:id" element={<ConversationView />} />
        <Route path="/notifications" element={<Notifications />} />
        <Route path="/help" element={<Help />} />
        <Route path="/profile" element={<Profile />} />
        <Route path="/builder/:step" element={<Builder />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
    </AuthProvider>
  )
}
