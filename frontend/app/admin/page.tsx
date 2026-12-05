"use client";

import { useCallback, useRef, useState } from "react";
import DevicePage from "@/components/DevicePage";
import HomePage from "@/components/HomePage";
import { EventsPage, HistoryPage, InfoPage, MatsPage, OrdersPage } from "@/components/SubPages";
import { NavBar, Toast } from "@/components/ui";
import VoiceAssistant from "@/components/VoiceAssistant";
import { useDevices, useStackRouter } from "@/lib/hooks";

export default function App() {
  const { devices, order, loaded, loadError, wsOk, tick } = useDevices();
  const { route, depth, push, back } = useStackRouter();
  const [toastText, setToastText] = useState<string | null>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const toast = useCallback((text: string) => {
    setToastText(text);
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToastText(null), 2600);
  }, []);

  let page: React.ReactNode;
  if (route.name === "home") {
    page = <HomePage devices={devices} order={order} loaded={loaded} loadError={loadError} wsOk={wsOk} tick={tick} onOpen={(id) => push({ name: "device", id })} />;
  } else {
    const device = devices[route.id];
    if (!device) {
      page = (
        <div className="page">
          <NavBar title="设备" onBack={back} />
          <div className="empty">{loaded ? "设备不存在" : "加载中…"}</div>
        </div>
      );
    } else if (route.name === "device") {
      page = <DevicePage device={device} onBack={back} onOpen={(p) => push({ name: p, id: route.id })} toast={toast} />;
    } else if (route.name === "history") {
      page = <HistoryPage id={route.id} tick={tick} onBack={back} />;
    } else if (route.name === "mats") {
      page = <MatsPage id={route.id} tick={tick} onBack={back} />;
    } else if (route.name === "orders") {
      page = <OrdersPage id={route.id} tick={tick} onBack={back} />;
    } else if (route.name === "events") {
      page = <EventsPage id={route.id} tick={tick} onBack={back} />;
    } else {
      page = <InfoPage device={device} wsOk={wsOk} onBack={back} />;
    }
  }

  return (
    <main className="app">
      <div key={`${depth}-${route.name}`} className={depth > 1 ? "slide-in" : "fade-in"}>
        {page}
      </div>
      <VoiceAssistant
        visible={route.name === "home" || route.name === "device"}
        deviceId={route.name === "home" ? undefined : route.id}
        toast={toast}
      />
      <Toast text={toastText} />
    </main>
  );
}
