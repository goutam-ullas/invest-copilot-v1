export const TAX_PATH_REVIEW = {
  status: "beta_unreviewed" as const,
  label: "Beta tax estimate",
  shortDisclosure: "Estimate only; the tax-path methodology has not yet completed independent professional review.",
  actionDisclosure: "Use it to compare routes, then verify rates, lot treatment, and filing consequences with a qualified tax professional before acting.",
};

export function taxReviewDisclosure(): string {
  return `${TAX_PATH_REVIEW.shortDisclosure} ${TAX_PATH_REVIEW.actionDisclosure}`;
}
