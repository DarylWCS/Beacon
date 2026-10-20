import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { AppShell } from './components/layout/AppShell';
import { Dashboard } from './pages/Dashboard';
import { EventListPage } from './pages/events/EventListPage';
import { EventCreatePage } from './pages/events/EventCreatePage';
import { EventEditPage } from './pages/events/EventEditPage';
import { AccumulatorListPage } from './pages/accumulators/AccumulatorListPage';
import { AccumulatorCreatePage } from './pages/accumulators/AccumulatorCreatePage';
import { AccumulatorEditPage } from './pages/accumulators/AccumulatorEditPage';
import { MetricListPage } from './pages/metrics/MetricListPage';
import { MetricCreatePage } from './pages/metrics/MetricCreatePage';
import { MetricEditPage } from './pages/metrics/MetricEditPage';
import { ReportListPage } from './pages/reports/ReportListPage';
import { ReportCreatePage } from './pages/reports/ReportCreatePage';
import { ReportEditPage } from './pages/reports/ReportEditPage';
import { BudgetListPage } from './pages/budgets/BudgetListPage';
import { BudgetCreatePage } from './pages/budgets/BudgetCreatePage';
import { BudgetEditPage } from './pages/budgets/BudgetEditPage';
import { BudgetUploadPage } from './pages/budgets/BudgetUploadPage';
import { ActivityListPage } from './pages/budgets/ActivityListPage';
import { ActivityEditPage } from './pages/budgets/ActivityEditPage';
import { ParametersPage } from './pages/parameters/ParametersPage';
import { TagListPage } from './pages/tags/TagListPage';
import { TagCreatePage } from './pages/tags/TagCreatePage';
import { TagEditPage } from './pages/tags/TagEditPage';
import { CDCMappingListPage } from './pages/cdcMappings/CDCMappingListPage';
import { CDCMappingCreatePage } from './pages/cdcMappings/CDCMappingCreatePage';
import { CDCMappingEditPage } from './pages/cdcMappings/CDCMappingEditPage';
import { BatchFeedListPage } from './pages/batchFeeds/BatchFeedListPage';
import { BatchFeedCreatePage } from './pages/batchFeeds/BatchFeedCreatePage';
import { BatchFeedEditPage } from './pages/batchFeeds/BatchFeedEditPage';
import { ConnectionListPage } from './pages/connections/ConnectionListPage';
import { ConnectionCreatePage } from './pages/connections/ConnectionCreatePage';
import { ConnectionEditPage } from './pages/connections/ConnectionEditPage';
import { ApiClientListPage } from './pages/apiClients/ApiClientListPage';
import { ApiClientCreatePage } from './pages/apiClients/ApiClientCreatePage';
import { ApiClientEditPage } from './pages/apiClients/ApiClientEditPage';
import { OdataViewsPage } from './pages/odata/OdataViewsPage';
import { PipelineOverviewPage } from './pages/PipelineOverviewPage';
import { SchemaOverviewPage } from './pages/schema/SchemaOverviewPage';
import { SchemaObjectsPage } from './pages/schema/SchemaObjectsPage';
import { SchemaObjectPage } from './pages/schema/SchemaObjectPage';
import { SchemaTargetsPage } from './pages/schema/SchemaTargetsPage';
import { SchemaChangesPage } from './pages/schema/SchemaChangesPage';
import { SchemaChangePage } from './pages/schema/SchemaChangePage';
import { SchemaReleasesPage } from './pages/schema/SchemaReleasesPage';
import { SchemaCataloguePage } from './pages/schema/SchemaCataloguePage';

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<AppShell />}>
          <Route index element={<Dashboard />} />
          <Route path="events" element={<EventListPage />} />
          <Route path="events/new" element={<EventCreatePage />} />
          <Route path="events/:id" element={<EventEditPage />} />
          <Route path="accumulators" element={<AccumulatorListPage />} />
          <Route path="accumulators/new" element={<AccumulatorCreatePage />} />
          <Route path="accumulators/:id" element={<AccumulatorEditPage />} />
          <Route path="metrics" element={<MetricListPage />} />
          <Route path="metrics/new" element={<MetricCreatePage />} />
          <Route path="metrics/:id" element={<MetricEditPage />} />
          <Route path="budgets" element={<BudgetListPage />} />
          <Route path="budgets/new" element={<BudgetCreatePage />} />
          <Route path="budgets/upload" element={<BudgetUploadPage />} />
          <Route path="budgets/activities" element={<ActivityListPage />} />
          <Route path="budgets/activities/:code" element={<ActivityEditPage />} />
          <Route path="budgets/:id" element={<BudgetEditPage />} />
          <Route path="parameters" element={<ParametersPage />} />
          <Route path="reports" element={<ReportListPage />} />
          <Route path="reports/new" element={<ReportCreatePage />} />
          <Route path="reports/:id" element={<ReportEditPage />} />
          <Route path="tags" element={<TagListPage />} />
          <Route path="tags/new" element={<TagCreatePage />} />
          <Route path="tags/:id" element={<TagEditPage />} />
          <Route path="cdc-mappings" element={<CDCMappingListPage />} />
          <Route path="cdc-mappings/new" element={<CDCMappingCreatePage />} />
          <Route path="cdc-mappings/:id" element={<CDCMappingEditPage />} />
          <Route path="batch-feeds" element={<BatchFeedListPage />} />
          <Route path="batch-feeds/new" element={<BatchFeedCreatePage />} />
          <Route path="batch-feeds/:id" element={<BatchFeedEditPage />} />
          <Route path="connections" element={<ConnectionListPage />} />
          <Route path="connections/new" element={<ConnectionCreatePage />} />
          <Route path="connections/:id" element={<ConnectionEditPage />} />
          <Route path="api-clients" element={<ApiClientListPage />} />
          <Route path="api-clients/new" element={<ApiClientCreatePage />} />
          <Route path="api-clients/:id" element={<ApiClientEditPage />} />
          <Route path="schema" element={<SchemaOverviewPage />} />
          <Route path="schema/objects" element={<SchemaObjectsPage />} />
          <Route path="schema/objects/:id" element={<SchemaObjectPage />} />
          <Route path="schema/targets" element={<SchemaTargetsPage />} />
          <Route path="schema/changes" element={<SchemaChangesPage />} />
          <Route path="schema/changes/:id" element={<SchemaChangePage />} />
          <Route path="schema/releases" element={<SchemaReleasesPage />} />
          <Route path="schema/catalogue" element={<SchemaCataloguePage />} />
          <Route path="odata-views" element={<OdataViewsPage />} />
          <Route path="pipeline" element={<PipelineOverviewPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
