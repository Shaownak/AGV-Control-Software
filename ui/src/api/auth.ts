import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

import { roleAllows, type Role, type TokenOut, type User } from "./types";

interface AuthState {
  token: string | null;
  user: User | null;
  setSession: (out: TokenOut) => void;
  logout: () => void;
  can: (required: Role) => boolean;
}

/** Session lives in sessionStorage: closing the app logs out. */
export const useAuth = create<AuthState>()(
  persist(
    (set, get) => ({
      token: null,
      user: null,
      setSession: (out) => set({ token: out.access_token, user: out.user }),
      logout: () => set({ token: null, user: null }),
      can: (required) => roleAllows(get().user?.role, required),
    }),
    {
      name: "fcs-auth",
      storage: createJSONStorage(() => sessionStorage),
      partialize: (s) => ({ token: s.token, user: s.user }),
    },
  ),
);
