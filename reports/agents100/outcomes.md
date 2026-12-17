# How simulation feedback affected the final design

**Caption.** The top panel partitions the 100 final submissions in each mode. A legal retrofit satisfies the product, cost and land constraints and implements at least one measure. No work also satisfies these static constraints. Over limit denotes excessive cost or land use. Output error includes unusable code and invalid product assignments. No project met all physical requirements in any mode.

**Conditions.** Qwen3.6-35B-A3B Q8_0 gave one direct answer or produced one Python draft followed by four opportunities to revise it. Python alone received static checks. The simulation arm also received SWMM or Radiance results after legal proposals. The two arms shared the same first proposal. The exploratory second run supplied a legal area-per-cost draft on the same projects. Both panels count projects. Each row totals 100.

**Interpretation.** The bottom panel compares the largest proportional constraint violation for the two final designs on each project. A tie may represent different designs with the same maximum violation. Unpaired means at least one final submission lacked a scorable physical result. With a model draft, feedback brought 19 projects closer and 17 farther from the targets. With a supplied draft, the corresponding counts were 18 and 25. No consistent advantage emerged. The diagnostic gives small and large changes equal weight and does not replace the original pass criterion.

The [PDF](outcomes.pdf) uses a 7.05-inch canvas for a full-width figure. Include the [LaTeX snippet](outcomes.tex) from the repository root with the graphicx package. The [plot script](../../experiments/agents100/plot.py) reads both summary files.
