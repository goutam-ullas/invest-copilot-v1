# PFIC Calculator — Tax Review Packet v1

**Date:** 2026-08-23
**Prepared for:** a qualified US tax professional (CPA, EA or tax attorney)
**Status of the software:** built, tested, and **refusing to serve results**
until this review is complete.

---

## 1. What we are asking you to do

We have built a free calculator that estimates the US federal tax consequences
of disposing of Indian mutual fund units treated as PFICs under the default
section 1291 regime. It is aimed at US-resident individuals of Indian origin
who hold legacy Indian funds and typically discover the issue at their first
filing.

We are not asking you to endorse a marketing claim. We are asking for four
specific things:

| # | Ask | Effort |
|---|---|---|
| 1 | **Supply 66 missing quarterly interest rates** (section 6621) and confirm the 20 we hold — see §4 | Mechanical; the binding gap |
| 2 | **Confirm or correct the computation** described in §3 against your own worked examples | The substantive review |
| 3 | **Rule on six conventions** we had to choose and have flagged — see §5 | Judgement calls |
| 4 | **Confirm the scope exclusions** in §6 are appropriate to state rather than model | Quick |

The software is written so that (1) is a data task independent of (2): the rate
tables live in a single 130-line file containing no logic, so they can be
checked without reading any code.

**Nothing ships until you sign off.** A flag in the code (`REVIEW_STATUS`)
holds the public routes closed, and a test fails if anyone flips it without
adding your worked examples as fixtures.

---

## 2. Why we are being careful

The audience for this tool is numerate, sceptical, and about to make a real
decision with real money on the strength of the number we show them. A wrong
number is indistinguishable from a right one to the person reading it, and the
whole product depends on being trusted by people who have already been failed
by advisers on both sides of this problem.

So the engine is built to refuse rather than estimate. It does not interpolate
a missing rate, carry a stale one forward, or approximate. Where it lacks an
input it returns an error naming exactly what is missing. That is why §4 exists.

---

## 3. The computation, as implemented

For a disposition of PFIC units held without a QEF or mark-to-market election:

1. **Lots.** Each acquisition is a separate lot with its own holding period. A
   monthly SIP is treated as one lot per instalment, not a single lot dated at
   the first instalment.
2. **Matching.** Units sold are matched against lots first-in-first-out. Basis
   is apportioned pro rata within a partially sold lot.
3. **Gain.** Per lot, `gain = proceeds − basis`. A lot showing a loss is
   excluded from allocation entirely (no section 1291 treatment).
4. **Ratable allocation.** Each lot's gain is spread evenly across every day of
   its holding period, then summed by calendar year. Days are counted per year,
   so leap years and partial years fall out naturally.
5. **Current-year slice.** The portion allocated to the year of disposition is
   treated as ordinary income at the taxpayer's marginal rate (defaulting to the
   year's highest ordinary rate). No interest charge.
6. **Prior-year slices.** Each earlier year's portion is taxed at **that year's
   highest ordinary income rate**, and carries an interest charge computed under
   section 6621 from that year's filing due date to the disposition year's
   filing due date, compounded daily.
7. **Total.** `deferred tax + interest + current-year tax`, also expressed as a
   share of the total gain.

Output is a **year-by-year derivation**, never a bare total: each year's
allocated amount, rate, tax, interest, and a per-quarter compounding trace.
Published components are rounded first and the headline ratio derived from those
same published figures, so checking the arithmetic by hand off the displayed
numbers reproduces the displayed percentage.

---

## 4. The rate tables — the binding gap

### 4a. Highest ordinary income rate by year

Currently held (please confirm, particularly the last row):

| Years | Rate |
|---|---|
| 1993–2000 | 39.6% |
| 2001 | 39.1% |
| 2002 | 38.6% |
| 2003–2012 | 35.0% |
| 2013–2017 | 39.6% |
| 2018–2026 | 37.0% |

Missing: **2027**.

### 4b. Section 6621 underpayment rate, by quarter

Currently held: **2020–2024 only** (20 quarters), and these need confirming.

Missing: **66 quarters**, which is what stops the calculator serving the
decade-plus holdings that matter most to this audience.

| Year | Quarters needed |
|---|---|
| 2006 | Q1 Q2 Q3 Q4 |
| 2007 | Q1 Q2 Q3 Q4 |
| 2008 | Q1 Q2 Q3 Q4 |
| 2009 | Q1 Q2 Q3 Q4 |
| 2010 | Q1 Q2 Q3 Q4 |
| 2011 | Q1 Q2 Q3 Q4 |
| 2012 | Q1 Q2 Q3 Q4 |
| 2013 | Q1 Q2 Q3 Q4 |
| 2014 | Q1 Q2 Q3 Q4 |
| 2015 | Q1 Q2 Q3 Q4 |
| 2016 | Q1 Q2 Q3 Q4 |
| 2017 | Q1 Q2 Q3 Q4 |
| 2018 | Q1 Q2 Q3 Q4 |
| 2019 | Q1 Q2 Q3 Q4 |
| 2025 | Q1 Q2 Q3 Q4 |
| 2026 | Q1 Q2 Q3 Q4 |
| 2027 | Q1 Q2 |

2006 is the practical floor because AMFI's public NAV history begins in April
2006, so the calculator cannot price a disposition of units acquired earlier.

Format requested — a table of `(year, quarter) → decimal rate` with the
governing revenue ruling cited for each, e.g.

```
(2019, 1): 0.06,   # Rev. Rul. 2018-32
```

---

## 5. Conventions we had to choose — please rule on these

Each of these is currently implemented one way and flagged in the code. We have
no attachment to any of them.

| # | Convention | As implemented | Question |
|---|---|---|---|
| 1 | Holding-period boundary | Day after acquisition through disposition date inclusive | Correct for the section 1291 ratable allocation? |
| 2 | Interest compounding basis | 365-day daily compounding, leap years not adjusted | Matches IRS practice? |
| 3 | Interest period | Filing due date of the allocated year → filing due date of the disposition year | Correct endpoints? |
| 4 | Filing due date | 15 April of the following year; weekend/holiday shifts ignored | Does the shift matter materially? |
| 5 | Lot matching | FIFO | Should specific identification be offered? It changes the answer materially for a long SIP |
| 6 | Current-year rate | Taxpayer's marginal rate, defaulting to the year's highest | Should the default be the highest, or should we require the user to supply it? |

---

## 6. Explicitly not modelled

Stated in every result the calculator returns, so users are not misled about
completeness. Please confirm this is the right line to draw for a free
first-pass tool:

- state and local tax
- the net investment income tax
- foreign tax credits for Indian tax paid
- the distribution-history test that determines whether a *distribution* is an
  excess distribution (the tool handles **dispositions** only)
- INR/USD currency conversion
- QEF elections
- mark-to-market elections
- specific identification of lots

We would also value your view on whether mark-to-market is realistically
available for Indian mutual fund units at all, given the marketability
requirement, and whether QEF is ever practically obtainable given that Indian
AMCs do not generally furnish PFIC Annual Information Statements.

---

## 7. Worked example, as the software currently computes it

$12,000 invested 1 January 2020 in a single lot; all units sold 30 June 2023 at
twice cost. Gain $12,000.

| Year | Allocated | Rate | Tax | Interest | Treatment |
|---|---:|---:|---:|---:|---|
| 2020 | $3,432.60 | 37.0% | $1,270.06 | $223.46 | prior-year deferred |
| 2021 | $3,432.60 | 37.0% | $1,270.06 | $178.76 | prior-year deferred |
| 2022 | $3,432.60 | 37.0% | $1,270.06 | $99.71 | prior-year deferred |
| 2023 | $1,702.19 | 37.0% | $629.81 | $0.00 | current-year ordinary |

| | |
|---|---:|
| Deferred tax | $3,810.19 |
| Interest charge | $501.93 |
| Current-year tax | $629.81 |
| **Total** | **$4,941.93** |
| **Share of gain consumed** | **41.2%** |

Please check this line by line. If the total is wrong we would rather know from
a $12,000 example than from a customer.

---

## 8. What happens after sign-off

1. Your rate tables replace the provisional ones.
2. Your worked examples become permanent test fixtures.
3. `REVIEW_STATUS` is flipped to `reviewed` with your sign-off recorded.
4. The calculator's public routes begin serving.
5. Any later change to the computation re-opens this review.

We would also like to discuss whether you would be willing to be **named** as
the reviewing professional on the tool, and separately whether you would take
referrals from users who need the underlying filing work done — the two are
independent and neither is a condition of the other.

---

*Nothing in this document is tax advice; it is a specification of software
seeking review. The software is not published and returns no results to any user
while this review is outstanding.*
