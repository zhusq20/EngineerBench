# How often do the two bids give a winner?

**Caption.** The vertical axis gives the percentage of sites with a winner among all sites in each panel. A compliant design wins against a failing one at every threshold. When both designs pass, the cheaper one wins if prices differ and the difference reaches the indicated percentage of the lower price. The point at zero counts every nonzero difference. Equal bids and two failures yield no winner. Markers highlight the reported thresholds of 0%, 1%, 2% and 5%.

**Conditions.** GPT-6.2 Astra and GPT-6.3 Astra each submitted one bid per site at medium reasoning effort with a 900-second limit. Python and the trial simulator shared eight calls. The pilot contains 16 floors and four drainage networks. The disjoint follow-up contains 19 floors and two networks on which a fixed program failed or, for floors, exceeded the certified minimum cost by more than 5%.

**Reproduction.** The [plot script](../../../experiments/bids/plot_separation.py) uses [pilot bids](../paired.csv) and [follow-up bids](paired.csv). The [PDF](separation.pdf) is designed for a 3.38-inch column with 8-point ticks and legend text and 9-point axis labels. Use the [LaTeX snippet](separation.tex) from the repository root.

**Interpretation.** Exactly 14 sites in each panel give a winner at zero tolerance. At 2%, four of the 21 follow-up sites still give a winner, compared with one of the 20 pilot sites. One follow-up outcome comes from a failed bid and stays decisive at every threshold. The curves describe how often the bids differ enough to choose a winner. They do not show which model wins.
