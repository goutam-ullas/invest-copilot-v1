/* Dawo web-push service worker — Item 11 (shipped DARK).
 *
 * Receives a push payload {title, body, url} and shows a notification; a click
 * focuses an existing Dawo tab (or opens one) at the payload URL. Registered
 * only by enableBrowserPush() in lib/client.ts, which is itself gated on a
 * configured VAPID key + the server-side PUSH_FANOUT_ENABLED flag — so this is
 * inert until push goes live. No caching/offline behavior (push-only).
 */

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (_e) {
    data = { body: event.data ? event.data.text() : "" };
  }
  const title = data.title || "Dawo";
  const options = {
    body: data.body || "",
    icon: "/icon-192.png",
    badge: "/icon-192.png",
    data: { url: data.url || "/" },
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

/* Tag a push-target URL with ?src=notification (before any #hash, handling an
 * existing ?query) so a push-driven return is attributed as PUSH. */
function tagPushSource(rawUrl) {
  try {
    var url = rawUrl || "/";
    var hashIdx = url.indexOf("#");
    var hash = hashIdx >= 0 ? url.slice(hashIdx) : "";
    var head = hashIdx >= 0 ? url.slice(0, hashIdx) : url;
    if (head.indexOf("src=") !== -1) return url; // already tagged
    head += (head.indexOf("?") >= 0 ? "&" : "?") + "src=notification";
    return head + hash;
  } catch (_e) {
    return rawUrl || "/";
  }
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = tagPushSource((event.notification.data && event.notification.data.url) || "/");
  event.waitUntil(
    self.clients
      .matchAll({ type: "window", includeUncontrolled: true })
      .then((clients) => {
        for (const client of clients) {
          if ("focus" in client) {
            client.navigate(url).catch(() => {});
            return client.focus();
          }
        }
        if (self.clients.openWindow) return self.clients.openWindow(url);
      }),
  );
});
