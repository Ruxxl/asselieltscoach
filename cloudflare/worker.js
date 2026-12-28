// Прокси /api/* на Render: из некоторых сетей *.onrender.com недоступен,
// поэтому браузер общается только с доменом Cloudflare.
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const target = new URL(url.pathname + url.search, env.BACKEND_ORIGIN);
    return fetch(new Request(target, request), { redirect: "manual" });
  },
};
