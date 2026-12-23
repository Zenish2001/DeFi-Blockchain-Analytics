# DeFi & Blockchain Analytics

[![Bitcoin Text-to-SQL CI](https://github.com/Zenish2001/DeFi-Blockchain-Analytics/actions/workflows/bitcoin-text-to-sql.yml/badge.svg)](https://github.com/Zenish2001/DeFi-Blockchain-Analytics/actions/workflows/bitcoin-text-to-sql.yml)

Two projects in one repository: a token exchange I built from scratch in Solidity, and a plain-English query tool for real Bitcoin data.

| Project | What it is | Live | Code |
|---|---|---|---|
| **SimpleAMM** | Uniswap v2-style exchange (Solidity) with a web interface | [simpleamm-zenish.vercel.app](https://simpleamm-zenish.vercel.app) | [`simple-amm/`](simple-amm/) · [`amm-web-ui/`](amm-web-ui/) |
| **Bitcoin Text-to-SQL** | Ask questions about Bitcoin blocks in English, get SQL and data | [Live demo](https://btc.zenishborad.me) | [`bitcoin-text-to-sql/`](bitcoin-text-to-sql/) |

## Skills shown

| Area | What these projects use |
|---|---|
| Smart contracts | Solidity, ERC-20, constant-product AMM math, Hardhat tests, 100% coverage |
| Web3 frontend | React, Vite, Ethers.js v6, MetaMask, reading event logs (`eth_getLogs`) |
| Blockchain data | Bitcoin Core RPC, data modeling (blocks, transactions, inputs, outputs) |
| Backend and data | Python, SQLite, SQL, Flask |
| AI | LLM Text-to-SQL with Gemini: prompt design with domain notes and examples, JSON output, conversation context, self-repair, accuracy benchmark |
| Testing | Hardhat (100% coverage), pytest with a fake LLM |
| DevOps | Docker, AWS EC2, Vercel, GitHub Actions |

## Requirements

| Project | You need |
|---|---|
| SimpleAMM contracts | Node.js 18+ and npm |
| SimpleAMM web interface | Node.js 18+. To trade: MetaMask on Sepolia and a little free Sepolia ETH |
| Bitcoin Text-to-SQL | Python 3.10+, a [Gemini API key](https://aistudio.google.com/apikey) (free), and a `bitcoin.db` built with `ingest.py` from a Bitcoin Core node |

---

## SimpleAMM

![SimpleAMM](docs/simpleamm.png)

- A constant-product (x·y = k) market maker: deposit, swap and withdraw, with a **0.30% fee** and transferable **ERC-20 LP tokens**.
- **100% line and branch test coverage** with Hardhat.
- The web interface reads the pool from Sepolia **without a wallet**, previews any trade on the curve before you send it, and rebuilds price history from the contract's event logs. With MetaMask on Sepolia you can mint free test tokens and trade.

```bash
# contracts and tests
cd simple-amm && npm install && npx hardhat test && npx hardhat coverage

# web interface
cd amm-web-ui && npm install && npm run dev      # http://localhost:5173
```

Details: [simple-amm/README.md](simple-amm/README.md) · [amm-web-ui/README.md](amm-web-ui/README.md)

---

## Bitcoin Text-to-SQL

![Bitcoin Text-to-SQL](docs/bitcoin.png)

- Blocks synced from my own **Bitcoin Core full node** over RPC into a normalized **SQLite** database (blocks, transactions, inputs, outputs).
- **Gemini** turns a question into SQL plus a one-line explanation. The query runs **read-only** (a SQLite authorizer permits only reads) with time and row limits.
- **Follow-up questions** ("now only the top 3"), **automatic repair** of SQL that fails, and **cached answers** for repeated questions.
- **9 of 12** correct on my original benchmark, wrong answers included on the page; a fairer grader and 7 more questions are included.
- Also has a dataset overview, a block and transaction explorer, and a schema browser. 28 unit tests run in GitHub Actions.

```bash
cd bitcoin-text-to-sql
pip install -r requirements.txt
export GEMINI_API_KEY=your_key
python chat_ui.py --db bitcoin.db                 # http://localhost:5000
```

Details: [bitcoin-text-to-sql/README.md](bitcoin-text-to-sql/README.md)

---

## Limits

- **SimpleAMM runs on a testnet.** It trades free test tokens on Sepolia and has not been independently audited. 100% coverage means every line and branch is exercised by a test, not that the contract is safe with real money.
- **A query can run and still be wrong.** The read-only connection, the authorizer and the time and row limits stop a query from changing data, not from answering the wrong question. That is why the SQL is always shown, and why the benchmark's misses are published (9 of 12 on the original set).
- **The data is a slice of the chain.** The demo database holds the blocks synced from my node (147,741 transactions in 65 blocks), so answers describe those blocks, not all of Bitcoin.
- **It depends on Gemini.** Questions that are not cached need a Gemini API key, and the public demo allows 6 questions a minute per visitor.

## Documentation

| Document | Contents |
|---|---|
| [SimpleAMM contracts](simple-amm/README.md) | The pool, the LP token, the price formula and the tests |
| [SimpleAMM web interface](amm-web-ui/README.md) | Reading the pool without a wallet, trading with MetaMask, history from event logs |
| [Bitcoin Text-to-SQL](bitcoin-text-to-sql/README.md) | Syncing the node, how a question becomes safe SQL, the benchmark and Docker |

## Layout

```
DeFi-Blockchain-Analytics/
├── simple-amm/            AMM contracts and tests
├── amm-web-ui/            React interface (live on Vercel)
└── bitcoin-text-to-sql/   node sync, Text-to-SQL web app, benchmark
```

## License

MIT, see [LICENSE](LICENSE).

**Zenish Borad** · [LinkedIn](https://www.linkedin.com/in/zenish-borad) · [GitHub](https://github.com/Zenish2001) · borad.z@northeastern.edu
