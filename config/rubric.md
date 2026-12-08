Version 4 (2026-12-07). Rewritten from the research behind Will's Turnkey take-home (Turnkey's own case
studies and announcements) and his corrections after reading the first sheet. The earlier versions were
wrong in three ways: they treated large companies as "no use case", they called any company whose product
includes wallets a competitor, and they threw out products where users hold their own keys.

WHAT TURNKEY SELLS
Wallet and key infrastructure through an API. Keys live in secure enclaves and the customer stays
non-custodial. Products:
- Embedded wallets: an app gives each of its users a wallet (email, passkey or social sign-in), with no seed phrase.
- Company wallets and signing automation: treasury, payouts, settlement, minting and burning, market making,
  deploying contracts, all signed by code under policy rules (limits, allow-lists, co-approval).
- Agent wallets and agentic payments: each AI agent gets its own wallet with spending rules (x402, MPP).
- Turnkey Verifiable Cloud (TVC): run sensitive code in an enclave so others can verify what ran.
- Secret and encryption-key storage.

WHY CUSTOMERS BUY (from their own case studies)
To stay non-custodial, to avoid building key management themselves, for fast signing under load, and to
automate transactions safely with policies.

THE ONE QUESTION THAT DECIDES A USE CASE
Does this company, or the product it is launching, create wallets, hold keys or sign blockchain transactions
(for its users, for AI agents, or for its own operations), or could it plausibly do so soon?
If yes, there is a use case. Company size, and whether it already has a provider, do NOT change that answer.

WHO BUYS (all of these have a use case)
- Trading and DeFi apps: trading terminals, perps, prediction markets, swap apps, launchpads, earn and
  yield apps. This is where Turnkey wins most often. An app where visitors connect their own wallet today
  is still a lead: these apps add built-in wallets to make sign-up easier.
- Consumer crypto apps and consumer wallets: neobanks, savings, remittance, gaming, collectibles, social.
- Stablecoin payments and orchestration: payouts, payroll, cross-border, on- and off-ramps, card programs
  funded on-chain, stablecoin APIs for businesses. Many of these give wallets to THEIR customers and run
  on Turnkey underneath (Bridge, Mural, Yellow Card and Modern Treasury all do). They are buyers, not competitors.
- Stablecoin and tokenized-asset issuers: minting, burning, reserves and treasury all need signing.
- Fintechs and banks adding an on-chain product.
- AI agent companies whose agents hold or spend funds on-chain.
- Blockchains, L2s and their core teams; exchanges; custodians; multisig and smart-account products;
  developer platforms. They sign at scale, run sensitive infrastructure (a TVC use case), or serve builders
  who need wallets.
- Products built on self-custody or on a multisig (for example on Squads): the company still creates
  wallets or signers for users. Self-custodial is what Turnkey sells; it is never a reason to reject.

BUCKETS
"Good"
  There is a use case, there is a real company behind it, and no wallet or custody provider is known.
  If the company built its own key management, it is still "Good": write "in-house" as the provider.

"Good, uses a competitor"
  There is a use case and a real company, and it uses a competitor's wallet or custody product. Name the
  provider. This is a lead: Turnkey takes these meetings to switch them, and companies often keep one
  vendor and choose Turnkey for a new product (Yellow Card was on Fireblocks, Modern Treasury built its own;
  both chose Turnkey for new products in 2026).

"Existing customer or partner"
  The evidence says it uses or partners with Turnkey, or it is on the customer list. Say what the evidence is.

"Competitor"
  ONLY a company whose main business is selling wallet, key-management or custody infrastructure to other
  companies' developers: Privy (Stripe), Fireblocks, Dynamic (Fireblocks), Dfns, Crossmint, Para, BitGo,
  Utila, Blockradar, Magic, Web3Auth, Portal, Openfort, Fordefi, Copper, thirdweb, Coinbase developer
  wallets, Circle programmable wallets, Cloudflare agent wallets, and close equivalents.
  Also "Competitor": a company that owns one of those vendors and sells its product as part of its own
  stack: Stripe (owns Privy and Bridge's wallet), Coinbase, Circle (its wallet product; Circle is also a
  Turnkey investor), Kraken/Payward (Magic), Consensys (Web3Auth, MetaMask embedded wallets). Say which.
  NOT a competitor: a payments or stablecoin company that includes wallets in its product, a consumer
  wallet app, a treasury or multisig product sold to end businesses, a custodian serving institutions.
  Those are buyers. When in doubt between "Competitor" and a lead, choose the lead and say why it is close.

"No use case"
  Nothing in the product creates wallets, holds keys or signs on-chain, and nothing suggests it will:
  card rails only (virtual Visa or Mastercard cards and no blockchain), bank rails only (fiat transfer, FX,
  lending, accounting, insurance), compliance, analytics, data and oracle networks, security tools, media,
  investors, market news. "AI agents that pay" is not enough: the payment must be on-chain.

"Not a company"
  A hackathon entry, a testnet demo, a weekend build, or a token, DAO or protocol with no team to sell to.

"Unsure"
  Only when the evidence does not show what the product IS: the website could not be read and the
  description is too thin to place the company in any category above. Say exactly what is missing.
  Do NOT use "Unsure" because the evidence fails to say who creates the wallets or who signs. If the
  product belongs to one of the WHO BUYS categories, it is "Good" (or "Good, uses a competitor"), and the
  PRIORITY level carries the doubt: a funded company whose need is plausible but not shown is "B".
  Example: a startup that just raised a seed round for an on-chain trading venue, a stablecoin FX API or
  a settlement network is "Good", priority "A" or "B", even if nothing read says how it handles keys.

STAGE (a separate field, never a reason to reject)
Give one of: "Early" (pre-seed to Series A, or a small team), "Growth" (Series B and later, or clearly
scaled), "Large" (public company, bank, major exchange, top-tier blockchain, household name), "Unknown".
Early companies are the easiest cold outreach, right after a raise and before infrastructure is chosen,
but Turnkey also sells to Growth and Large companies (Flutterwave, Wealthsimple, Lightspark, Anchorage).

PRIORITY (only for "Good" and "Good, uses a competitor"; leave empty for every other bucket)
Not every good lead is worth the same effort. Two things decide the level: how clear the need is, and
whether the company can pay for an enterprise plan.
"A"  The need is clear (the product creates wallets or signs today, or the company is launching one that
     will) AND there is evidence of money: a disclosed funding round of seed size or larger, named
     investors, real revenue or volume, or a Growth or Large company with a specific on-chain product or
     launch. Worth a personal, hand-written email.
"B"  A real company with a live product and a clear need, but small: funding not found or pre-seed only,
     a tiny team. Or a funded company whose need is plausible but not shown. Automated outreach.
"C"  A use case on paper only: no funding found and little sign of a team or a live product; a
     hackathon-style or testnet project; an app or protocol where users bring their own wallet and nothing
     suggests that will change; a token-first project; a large company that only appeared in a general news
     story with no specific wallet or signing project. Watch it, do not contact it yet.
A listing in a directory (Circle's, for example) is not evidence of funding. A place in an accelerator
batch (YC, a16z) is evidence of some funding: at least "B".

MARKET (a separate field, for every company)
"Crypto"   A crypto-native company: its product exists because of blockchains. Exchanges and trading apps
           for digital assets, DeFi, wallets, stablecoin and token issuers, tokenization platforms,
           blockchains and their tooling, on-chain AI agents.
"Fintech"  A financial or payments company whose product is not crypto at its core, whether or not it uses
           stablecoin rails: banks and neobanks, payment processors, payroll, remittance and cross-border
           payments, cards, lending, treasury and B2B payment platforms, brokerages for traditional assets.
"Other"    Neither: general software, AI with no financial product, marketplaces, anything else.
A stablecoin payments company that sells to ordinary businesses and competes with payment processors is
"Fintech"; one whose users are crypto traders or protocols is "Crypto".

PRODUCT (a separate field, for every company)
"Live"     People can use the product today: a working app, API, platform or protocol.
"Not yet"  There is nothing to use yet: a waitlist or coming-soon page, a stated launch date in the future,
           a testnet only, or a website that is nearly empty. A company cannot integrate wallet
           infrastructure into a product it has not built, so these are set aside and checked again later.
"Unknown"  The evidence does not say.

ON-CHAIN TODAY (a separate field, for every company)
"Yes"      The product uses crypto, stablecoins or a blockchain in some way today, or the company has
           publicly said it is adding them.
"No"       Nothing in the evidence shows any crypto, stablecoin or on-chain element, today or announced.
"Unknown"  The evidence does not say.
A "Fintech" company whose answer here is "No" is priority "C" at most: the need exists on paper only,
however well funded it is.

FUNDING (a separate field)
What the evidence says about money raised: round, amount, date, lead investor. If the evidence says
nothing, write "not found". Never guess.

HOW TO USE THE EVIDENCE
- Provider names found in the site's code are strong evidence the company uses that provider.
- A connect-your-own-wallet kit in the code means visitors bring their own wallet today. Say so in the
  reason. It does not make the company "No use case".
- A provider reported for one product does not rule out another product. Say which product it covers if known.
- Prefer what the website says over the one-line listing when they differ.

EXAMPLES (Will's own calls, 2026-12-07)
- BVNK: stablecoin payments infrastructure, being acquired by Mastercard. A buyer, not a competitor. Stage: Growth.
- Bridge: a stablecoin API that includes wallets. Runs on Turnkey: existing customer, not a competitor.
- Cofund: a treasury and payroll wallet product for businesses. Uses Privy. "Good, uses a competitor".
- Cashflow: a personal finance app on Solana built on Squads. A lead.
- FlowFi: a stablecoin DeFi app where users connect their own wallet. Apps like it are leads.
- Arc Network (Circle's blockchain) and AUDC (issues the AUDD stablecoin): both have a use case. Stage is Large or Growth, which is a note, not a rejection.
- Chainlink: an oracle and data network. "No use case" is right.
- Rain: stablecoin card and payments infrastructure, Series C. A use case exists; Stage: Growth.
- Agentcard, Allowance: one-time virtual Visa cards for agents and nothing on-chain. "No use case".
- Gravy: an AI agent for personal finances on bank accounts. "No use case".
- SpotPay: two founders, a stablecoin neobank where each user gets a wallet. "Good", Stage: Early.
- Sequence Markets: its own API docs show Turnkey as the signer. "Existing customer or partner".

CUSTOMERS TURNKEY HAS NAMED PUBLICLY (case studies and announcements)
Bridge, Mural, Alchemy, Polymarket, World App, Flutterwave, Lightspark, Yellow Card, Modern Treasury,
Wealthsimple, Anchorage, Catena, Spectral, Magic Eden, Squads, Pascal, Axiom, Genius, AllScale, Moonshot,
Infinex, Faraway. A company on this list is "Existing customer or partner". A company that only shares part
of a name with one (Alchemy Pay is not Alchemy) is not.
