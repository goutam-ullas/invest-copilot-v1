import React, { createContext, useCallback, useContext, useMemo, useState } from "react";

type ComposerInsetContextValue = {
  bottomInset: number;
  setBottomInset: (value: number) => void;
};

const ComposerInsetContext = createContext<ComposerInsetContextValue>({
  bottomInset: 0,
  setBottomInset: () => {},
});

export function ComposerInsetProvider({ children }: { children: React.ReactNode }) {
  const [bottomInset, setBottomInsetState] = useState(0);

  const setBottomInset = useCallback((value: number) => {
    const rounded = Math.max(0, Math.round(value));
    setBottomInsetState((prev) => (Math.abs(prev - rounded) < 2 ? prev : rounded));
  }, []);

  const value = useMemo(
    () => ({ bottomInset, setBottomInset }),
    [bottomInset, setBottomInset],
  );

  return (
    <ComposerInsetContext.Provider value={value}>
      {children}
    </ComposerInsetContext.Provider>
  );
}

export function useComposerBottomInset() {
  return useContext(ComposerInsetContext).bottomInset;
}

export function useSetComposerBottomInset() {
  return useContext(ComposerInsetContext).setBottomInset;
}
