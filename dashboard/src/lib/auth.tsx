import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { checkPin, UNAUTHORIZED_EVENT } from "@/lib/api";
import { clearPin, getPin, hasPin, setPin } from "@/lib/pin";

interface AuthValue {
  authed: boolean;
  login: (pin: string) => Promise<boolean>;
  logout: () => void;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [authed, setAuthed] = useState<boolean>(() => hasPin());

  // E-03: any 401 from the API revokes the local session immediately.
  useEffect(() => {
    const onUnauthorized = () => setAuthed(false);
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, []);

  // A stored PIN may be stale (the operator rotated it on the server). Verify
  // it once so the shell never opens on a lie.
  useEffect(() => {
    const stored = getPin();
    if (!stored) return;
    let cancelled = false;
    checkPin(stored).then((ok) => {
      if (!cancelled && !ok) {
        clearPin();
        setAuthed(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const login = async (pin: string) => {
    const clean = pin.trim();
    if (!clean) return false;
    const ok = await checkPin(clean);
    if (!ok) return false;
    setPin(clean);
    setAuthed(true);
    return true;
  };
  const logout = () => {
    clearPin();
    setAuthed(false);
  };

  return <AuthContext.Provider value={{ authed, login, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}

export function currentPin(): string {
  return getPin();
}
