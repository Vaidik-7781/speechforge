import { useState } from "react";
import Dashboard from "./pages/Dashboard";
import JobDetail from "./pages/JobDetail";

export default function App() {
  const [currentJobId, setCurrentJobId] = useState(null);

  return currentJobId ? (
    <JobDetail jobId={currentJobId} onBack={() => setCurrentJobId(null)} />
  ) : (
    <Dashboard onJobSelect={setCurrentJobId} />
  );
}
