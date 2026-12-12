// FILE: corpsite-ui/app/tasks/page.tsx
import TasksPageClient from "./_components/TasksPageClient";
import TimesheetReviewQueue from "./TimesheetReviewQueue";

export default function TasksPage() {
  return <><TimesheetReviewQueue /><TasksPageClient /></>;
}
