import TimesheetReviewCard from "../TimesheetReviewCard";

export default async function TimesheetReviewPage({ params }: { params: Promise<{ taskId: string }> }) {
  const { taskId } = await params;
  return <TimesheetReviewCard taskId={Number(taskId)} />;
}
