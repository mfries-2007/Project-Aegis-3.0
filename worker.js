export default {
  async fetch(request, env, ctx) {
    // Simple handler - redirect or return status
    return new Response("Aegis Live Trading Bot", { status: 200 });
  },
};