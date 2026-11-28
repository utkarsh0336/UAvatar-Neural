// UAV-008: run Epic's signalling server (Wilbur) but listening on 127.0.0.1 only. Wilbur has no bind option, so every
// server listen() is forced to the loopback address before Wilbur loads. Only the UAvatar backend reaches it.
// Usage: node wilbur_local.cjs <path-to-SignallingWebServer/dist/index.js> [wilbur args...]
const net = require('net');
const listen = net.Server.prototype.listen;
net.Server.prototype.listen = function (...args) {
  if (typeof args[0] === 'object' && args[0] !== null) args[0] = { ...args[0], host: '127.0.0.1' };
  else if (typeof args[0] === 'number' || typeof args[0] === 'string') {
    const cb = typeof args[args.length - 1] === 'function' ? args.pop() : undefined;
    args = [Number(args[0]), '127.0.0.1', ...(cb ? [cb] : [])];
  }
  return listen.apply(this, args);
};
const entry = process.argv[2];
process.argv.splice(2, 1);
require(entry);
