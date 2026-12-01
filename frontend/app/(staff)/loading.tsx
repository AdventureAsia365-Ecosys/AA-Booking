// AA-1199 (S300 audit Q8): the kit's route loading state (a page skeleton in the kit PageFrame, announced once) while
// the next staff page renders on the server.
import { RouteLoading } from "@/ui/core/RouteStates";

export default function StaffLoading() {
  return <RouteLoading frame />;
}
