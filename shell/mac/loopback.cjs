// Keep the official server on loopback in the test job.
const { Server } = require('node:net');
const listen = Server.prototype.listen;
Server.prototype.listen = function (port, ...args) {
    if (typeof port === 'number') {
        if (typeof args[0] === 'string') args.shift();
        return listen.call(this, port, '127.0.0.1', ...args);
    }
    if (port?.port !== undefined) port = { ...port, host: '127.0.0.1' };
    return listen.call(this, port, ...args);
};
