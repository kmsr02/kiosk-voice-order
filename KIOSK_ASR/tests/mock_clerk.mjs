// Use the real AI-Clerk HTTP/ordering implementation, with no external AI or audio devices.
import {pathToFileURL} from 'node:url';
import path from 'node:path';
const root = process.argv[2];
const load = name => import(pathToFileURL(path.join(root, 'server', name)).href);
const {createServer} = await load('http.js');
const {OrderService} = await load('service.js');
const {MockProvider} = await load('providers.js');
const {loadCatalog} = await load('catalog.js');
const catalog = await loadCatalog(path.join(root, 'docs/menu-data.js'));
const provider = new MockProvider();
provider.transcribe = async () => { throw new Error('Text integration must not call server STT'); };
provider.speak = async () => ({mimeType:'audio/wav', base64:'UklGRg=='});
const server = createServer(new OrderService(catalog, provider), {tokens:{test:'integration-test-token'}, provider:'mock'});
server.listen(0, '127.0.0.1', () => console.log(JSON.stringify({port:server.address().port})));
process.stdin.resume();
process.stdin.on('end', () => {server.closeAllConnections();server.close();});
