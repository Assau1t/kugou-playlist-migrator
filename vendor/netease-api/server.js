const { serveNcmApi } = require('@neteasecloudmusicapienhanced/api');

const port = Number(process.env.PORT || 3001);
const host = process.env.HOST || '127.0.0.1';

serveNcmApi({
  checkVersion: false,
  port,
  host,
}).catch((err) => {
  console.error(err);
  process.exit(1);
});
