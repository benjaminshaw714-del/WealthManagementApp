export function spreadMonthCount(startMonth: string, endMonth: string) {
  if (!startMonth || !endMonth || startMonth > endMonth) return 0
  return (Number(endMonth.slice(0, 4)) - Number(startMonth.slice(0, 4))) * 12
    + Number(endMonth.slice(5, 7)) - Number(startMonth.slice(5, 7)) + 1
}
