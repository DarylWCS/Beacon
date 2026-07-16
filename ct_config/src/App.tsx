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
import { TagListPage } from './pages/tags/TagListPage';
import { TagCreatePage } from './pages/tags/TagCreatePage';
import { TagEditPage } from './pages/tags/TagEditPage';
import { CDCMappingListPage } from './pages/cdcMappings/CDCMappingListPage';
import { CDCMappingCreatePage } from './pages/cdcMappings/CDCMappingCreatePage';
import { CDCMappingEditPage } from './pages/cdcMappings/CDCMappingEditPage';
import { EntityTrackerListPage } from './pages/entityTrackers/EntityTrackerListPage';
import { EntityTrackerCreatePage } from './pages/entityTrackers/EntityTrackerCreatePage';
import { EntityTrackerEditPage } from './pages/entityTrackers/EntityTrackerEditPage';
import { BatchFeedListPage } from './pages/batchFeeds/BatchFeedListPage';
import { BatchFeedCreatePage } from './pages/batchFeeds/BatchFeedCreatePage';
import { BatchFeedEditPage } from './pages/batchFeeds/BatchFeedEditPage';
import { ConnectionListPage } from './pages/connections/ConnectionListPage';
import { ConnectionCreatePage } from './pages/connections/ConnectionCreatePage';
import { ConnectionEditPage } from './pages/connections/ConnectionEditPage';
import { ApiClientListPage } from './pages/apiClients/ApiClientListPage';
import { ApiClientCreatePage } from './pages/apiClients/ApiClientCreatePage';
import { PipelineOverviewPage } from './pages/PipelineOverviewPage';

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
          <Route path="tags" element={<TagListPage />} />
          <Route path="tags/new" element={<TagCreatePage />} />
          <Route path="tags/:id" element={<TagEditPage />} />
          <Route path="cdc-mappings" element={<CDCMappingListPage />} />
          <Route path="cdc-mappings/new" element={<CDCMappingCreatePage />} />
          <Route path="cdc-mappings/:id" element={<CDCMappingEditPage />} />
          <Route path="entity-trackers" element={<EntityTrackerListPage />} />
          <Route path="entity-trackers/new" element={<EntityTrackerCreatePage />} />
          <Route path="entity-trackers/:id" element={<EntityTrackerEditPage />} />
          <Route path="batch-feeds" element={<BatchFeedListPage />} />
          <Route path="batch-feeds/new" element={<BatchFeedCreatePage />} />
          <Route path="batch-feeds/:id" element={<BatchFeedEditPage />} />
          <Route path="connections" element={<ConnectionListPage />} />
          <Route path="connections/new" element={<ConnectionCreatePage />} />
          <Route path="connections/:id" element={<ConnectionEditPage />} />
          <Route path="api-clients" element={<ApiClientListPage />} />
          <Route path="api-clients/new" element={<ApiClientCreatePage />} />
          <Route path="pipeline" element={<PipelineOverviewPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
