// Run with node --test tests/dashboard-refresh.test.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function card(id) {
    const nodes = new Map();
    return {
        dataset: { instrumentId: id },
        querySelectorAll: () => [],
        querySelector(selector) {
            if (!nodes.has(selector)) nodes.set(selector, {
                options: [], checked: true,
                replaceWith(node) { nodes.set(selector, node); }
            });
            return nodes.get(selector);
        }
    };
}

test('file and start preference follow instrument ID across repeated polls', () => {
    let cards = [card('meter'), card('vna')];
    const document = {
        body: { dataset: {} },
        querySelectorAll: () => cards,
        getElementById: () => ({ addEventListener() {} })
    };
    const context = vm.createContext({
        document, sessionStorage: { getItem() {} }, setInterval() {},
        Headers, fetch: () => new Promise(() => {})
    });
    vm.runInContext(fs.readFileSync('src/scpi_emulator/static/dashboard.js', 'utf8'), context);
    const input = cards[0].querySelector('.scenario-file');
    input.files = [{ name: 'readings.json' }];
    cards[0].querySelector('.scenario-start').checked = false;
    for (let poll = 0; poll < 3; poll++) {
        const saved = context.captureInstrumentUi();
        cards = cards.reverse().map(c => card(c.dataset.instrumentId));
        context.restoreInstrumentUi(saved);
        for (const item of cards) {
            const meter = item.dataset.instrumentId === 'meter';
            assert.equal(item.querySelector('.scenario-file') === input, meter);
            assert.equal(item.querySelector('.scenario-start').checked, !meter);
        }
    }
});
