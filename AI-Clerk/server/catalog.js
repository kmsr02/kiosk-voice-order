import { readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { parse } from 'acorn';
import { z } from 'zod';
import { requireValue } from './errors.js';

const productSchema = z.object({
  id: z.string().regex(/^[a-z0-9-]+$/), name: z.string().min(1),
  price: z.number().int().nonnegative(),
  temperatures: z.array(z.enum(['ICE', 'HOT', '없음'])).min(1),
  tags: z.array(z.string()),
}).strict();
const schema = z.array(z.object({
  id: z.string().regex(/^[a-z0-9-]+$/), name: z.string().min(1), items: z.array(productSchema).min(1),
}).strict()).min(1);

function literal(node) {
  if (node.type === 'Literal' && ['string', 'number', 'boolean'].includes(typeof node.value)) return node.value;
  if (node.type === 'ArrayExpression') return node.elements.map(literal);
  if (node.type === 'ObjectExpression') {
    const result = Object.create(null);
    for (const p of node.properties) {
      if (p.type !== 'Property' || p.computed || p.method || p.kind !== 'init' || p.shorthand) throw new Error('Only literal catalog properties are allowed');
      const key = p.key.type === 'Identifier' ? p.key.name : p.key.value;
      if (typeof key !== 'string' || ['__proto__', 'prototype', 'constructor'].includes(key) || Object.hasOwn(result, key)) throw new Error('Invalid catalog property');
      result[key] = literal(p.value);
    }
    return result;
  }
  throw new Error('Catalog may contain only data, never executable expressions');
}

export function parseCatalog(source) {
  const ast = parse(source, { ecmaVersion: 'latest' });
  const expression = ast.body[0]?.expression;
  if (ast.body.length !== 1 || expression?.type !== 'AssignmentExpression' || expression.operator !== '=' ||
      expression.left.type !== 'MemberExpression' || expression.left.computed ||
      expression.left.object.name !== 'window' || expression.left.property.name !== 'kioskCatalog') {
    throw new Error('Expected a single window.kioskCatalog assignment');
  }
  const categories = schema.parse(literal(expression.right));
  const ids = new Set();
  for (const entry of categories.flatMap(c => [c, ...c.items])) {
    if (ids.has(entry.id)) throw new Error(`Duplicate catalog ID: ${entry.id}`);
    ids.add(entry.id);
  }
  for (const item of categories.flatMap(c => c.items)) {
    if (item.temperatures.includes('없음') && item.temperatures.length !== 1) throw new Error('Food cannot have drink temperatures');
  }
  return { categories, version: createHash('sha256').update(source).digest('hex') };
}
export async function loadCatalog(file) { return parseCatalog(await readFile(file, 'utf8')); }
export function findItem(catalog, id) { return catalog.categories.flatMap(c => c.items).find(i => i.id === id); }
export function categoryFor(catalog, id) { return catalog.categories.find(c => c.items.some(i => i.id === id)); }
export const requestNames = ['덜 달게','얼음 적게','무지방 우유','빨대 제외','따로 포장','일회용품 제외'];
const requestAliases = new Map([
  ['덜 달게',['덜달게','덜달게해주세요','덜달게요','당도낮게']],
  ['얼음 적게',['얼음적게','얼음조금','얼음적게해주세요']],
  ['무지방 우유',['무지방우유','무지방우유로','무지방우유로변경']],
  ['빨대 제외',['빨대제외','빨대없이','빨대없이로','빨대없음','빨대빼기','빨대빼주세요','빨대제거']],
  ['따로 포장',['따로포장','개별포장','따로포장해주세요']],
  ['일회용품 제외',['일회용품제외','일회용품없이','일회용품없음']],
].flatMap(([canonical,aliases])=>aliases.map(alias=>[alias,canonical])));
export function normalizeRequests(requests) {
  if(requests==null) return null;
  // Unknown requests remain intact so validation can reject them, never silently drop them.
  return [...new Set(requests.map(value=>requestAliases.get(value.normalize('NFKC').replace(/[\s.,!?。]/g,'')) || value))];
}
export function requestOptions(item, temperature) {
  if (item.temperatures.includes('없음')) return ['따로 포장', '일회용품 제외'];
  return ['덜 달게', ...(temperature === 'ICE' ? ['얼음 적게'] : []),
    ...(['coffee-basic', 'cafe-latte', 'vanilla-latte', 'cafe-mocha'].includes(item.id) ? ['무지방 우유'] : []), '빨대 제외'];
}
export function validateItem(catalog, candidate, complete = true) {
  const item = findItem(catalog, candidate.itemId);
  requireValue(item, 'invalid_item', '메뉴에 없는 상품입니다.');
  const food = item.temperatures.includes('없음');
  if (candidate.temperature != null) requireValue(item.temperatures.includes(candidate.temperature), 'invalid_temperature', '이 메뉴에서 선택할 수 없는 온도입니다.');
  if (candidate.size != null) requireValue((food ? ['regular'] : ['regular', 'large']).includes(candidate.size), 'invalid_size', '이 메뉴에서 선택할 수 없는 크기입니다.');
  if (candidate.quantity != null) requireValue(Number.isInteger(candidate.quantity) && candidate.quantity >= 1 && candidate.quantity <= 99, 'invalid_quantity', '수량은 1개부터 99개까지 선택할 수 있습니다.');
  if (candidate.requests != null) requireValue(candidate.requests.every(r => requestOptions(item, candidate.temperature).includes(r)), 'invalid_request', '선택한 메뉴와 온도에 맞지 않는 요청사항입니다.');
  if (complete) requireValue(['temperature','size','quantity','requests'].every(k => candidate[k] != null), 'missing_options', '필요한 옵션을 먼저 선택해 주세요.');
  return item;
}
export function price(catalog, line) { return (findItem(catalog, line.itemId).price + (line.size === 'large' ? 500 : 0)) * line.quantity; }
export function total(catalog, cart) { return cart.reduce((sum, line) => sum + price(catalog, line), 0); }
