import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import "./index.css";
import Home from "./pages/Home";
import Kitchen from "./pages/Kitchen";
import Manager from "./pages/Manager";
import QrCodes from "./pages/QrCodes";
import Queue from "./pages/Queue";
import TablePage from "./pages/TablePage";
import Waiter from "./pages/Waiter";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/queue" element={<Queue />} />
        <Route path="/t/:code" element={<TablePage />} />
        <Route path="/waiter" element={<Waiter />} />
        <Route path="/kitchen" element={<Kitchen />} />
        <Route path="/manager" element={<Manager />} />
        <Route path="/qr" element={<QrCodes />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
