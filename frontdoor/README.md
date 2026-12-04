# Retired: the front door Worker

This was a Worker bound to `kbird.ai/dead-mans-hand*` while the account's
Function quota was exhausted and the real route stopped answering. It is not
deployed and must not be: the kbird site already serves that route through its
own Pages Function (`site/dist/functions/dead-mans-hand/[[path]].js`), which
proxies onto the room so wallets inject on the right origin and the Washington
geoblock stays in force. Deploying this Worker shadows that Function and serves
a landing page where the table should be.

`landing.html` and `worker.js` are kept only as the record of what the overlay
served. The content fixes from it (hero CTA, six-seat roster) were applied to
`site/build.py` in the kbird repo instead.
