import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from "react";
import { api } from "../api.js";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [account, setAccount] = useState(null);
  const [loading, setLoading] = useState(true);

  const refreshAccount = useCallback(async () => {
    try {
      const result = await api.me();
      setAccount(result.account ?? result);
      return result.account ?? result;
    } catch {
      setAccount(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshAccount();
  }, [refreshAccount]);

  const login = async (email, password) => {
    const result = await api.login(email, password);
    const signedInAccount = result.account ?? result;
    setAccount(signedInAccount);
    return signedInAccount;
  };

  const signup = async (name, email, password) => {
    const result = await api.signup(name, email, password);
    const signedInAccount = result.account ?? result;
    setAccount(signedInAccount);
    return signedInAccount;
  };

  const logout = async () => {
    await api.logout();
    setAccount(null);
  };

  return (
    <AuthContext.Provider
      value={{
        account,
        loading,
        login,
        signup,
        logout,
        refreshAccount,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);

  if (!context) {
    throw new Error("useAuth must be used inside AuthProvider");
  }

  return context;
}