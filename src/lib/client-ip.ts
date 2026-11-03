// The browser's IP address as this Next.js server sees it, forwarded to the backend as X-Client-IP
// for the audit log and the per-IP sign-in limit (Stage 7). No imports, so it is unit-tested.
//
// Next.js fills X-Forwarded-For with the connecting address only when the request has none, so
// the right-most entry is the one added by the nearest proxy. Behind a reverse proxy that sets
// X-Forwarded-For itself (for example nginx: proxy_set_header X-Forwarded-For $remote_addr), it is
// the browser's real address. Without one, a client can send its own header; the backend then
// records that value, and only the per-IP sign-in limit can be avoided (the account lockout and
// the per-user API limit do not depend on the IP).

const MAX_LENGTH = 64;
const IPV4 = /^(\d{1,3}\.){3}\d{1,3}$/;
const IPV6 = /^[0-9a-f:.]+$/i;

function clean(value: string): string | null {
  let ip = value.trim();
  if (ip.startsWith("::ffff:") && IPV4.test(ip.slice(7))) ip = ip.slice(7); // IPv4 seen over IPv6
  if (!ip || ip.length > MAX_LENGTH) return null;
  return IPV4.test(ip) || (ip.includes(":") && IPV6.test(ip)) ? ip : null;
}

export function clientIpFrom(forwardedFor: string | null, realIp: string | null): string | null {
  const entries = (forwardedFor ?? "").split(",").map((part) => part.trim()).filter(Boolean);
  const nearest = entries.at(-1);
  return (nearest && clean(nearest)) || (realIp && clean(realIp)) || null;
}

/** The browser's User-Agent, shortened for the sessions list. */
export function clientUserAgent(value: string | null): string | null {
  const agent = (value ?? "").trim();
  return agent ? agent.slice(0, 255) : null;
}
