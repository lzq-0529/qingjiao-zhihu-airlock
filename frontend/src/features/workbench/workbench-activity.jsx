import React, { createContext, useContext, useMemo, useState } from "react";

const EMPTY = { uploading: 0, recognizing: 0, review: 0, done: 0, pending: 0 };

const WorkbenchActivityContext = createContext({
  activity: EMPTY,
  recognizing: 0,
  reportActivity: () => {},
  reportRecognizing: () => {},
});

export function WorkbenchActivityProvider({ children }) {
  const [activity, setActivity] = useState(EMPTY);
  const value = useMemo(
    () => ({
      activity,
      recognizing: activity.recognizing,
      reportActivity: setActivity,
      reportRecognizing: (count) => setActivity((current) => ({ ...current, recognizing: count })),
    }),
    [activity]
  );
  return <WorkbenchActivityContext.Provider value={value}>{children}</WorkbenchActivityContext.Provider>;
}

export function useWorkbenchActivity() {
  return useContext(WorkbenchActivityContext);
}
