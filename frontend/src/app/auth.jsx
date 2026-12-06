import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { getJson, postJson } from "./api";
import { isGuest, shouldStartTrial } from "./guest-trial.js";
import { setActiveCacheUser } from "../features/workbench/workbench-config.js";
import { resetDocumentLibrary } from "../features/documents/document-library.js";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [ready, setReady] = useState(false);
  const [trial, setTrial] = useState(null);
  const [signedOut, setSignedOut] = useState(false);
  const userRef = useRef(null);
  userRef.current = user;

  const applyUser = useCallback((nextUser) => {
    setActiveCacheUser(nextUser?.id || "");
    resetDocumentLibrary();
    setUser(nextUser);
  }, []);

  const startGuest = useCallback(async () => {
    const data = await postJson("/api/auth/guest", {});
    setSignedOut(false);
    applyUser(data);
    return data;
  }, [applyUser]);

  useEffect(() => {
    let alive = true;
    (async () => {
      const [me, config] = await Promise.all([
        getJson("/api/auth/me").catch(() => null),
        getJson("/api/auth/config").catch(() => null),
      ]);
      if (!alive) return;
      const trialConfig = config?.guest_trial || null;
      setTrial(trialConfig);
      if (me) {
        applyUser(me);
      } else if (shouldStartTrial({ user: null, trial: trialConfig, pathname: window.location.pathname })) {
        await startGuest().catch(() => applyUser(null));
      } else {
        applyUser(null);
      }
      if (alive) setReady(true);
    })();
    function onUnauthorized() {
      // An expired guest simply starts a fresh trial; a member goes back to sign-in.
      if (isGuest(userRef.current)) {
        startGuest().catch(() => applyUser(null));
      } else {
        applyUser(null);
      }
    }
    window.addEventListener("szzz:unauthorized", onUnauthorized);
    return () => {
      alive = false;
      window.removeEventListener("szzz:unauthorized", onUnauthorized);
    };
  }, [startGuest, applyUser]);

  const value = useMemo(
    () => ({
      user,
      ready,
      trial,
      signedOut,
      isGuest: isGuest(user),
      startGuest,
      async login(payload) {
        const data = await postJson("/api/auth/login", payload);
        setSignedOut(false);
        applyUser(data);
        return data;
      },
      async register(payload) {
        const data = await postJson("/api/auth/register", payload);
        setSignedOut(false);
        applyUser(data);
        return data;
      },
      async logout() {
        setSignedOut(true);
        applyUser(null);
        await postJson("/api/auth/logout", {});
      },
    }),
    [user, ready, trial, signedOut, startGuest, applyUser]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("AuthProvider missing");
  return value;
}
