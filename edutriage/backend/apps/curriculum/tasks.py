import logging
from datetime import datetime
from django.utils import timezone
from django.conf import settings
from huey import crontab
from huey.contrib.djhuey import task
from .models import IngestionJob, CorpusVersion

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Ingestion task (placeholder implementation)
# ---------------------------------------------------------------------------
@task(priority=5, context=True)
def ingest_textbook_task(job_id: int):
    """Background task that processes a textbook ingestion job.
    In a real implementation this would parse the uploaded file, create Chapter,
    Lesson and Chunk objects, and update the job status.
    For now we simply mark the job as succeeded after a short delay.
    """
    try:
        job = IngestionJob.objects.select_for_update().get(pk=job_id)
        job.status = IngestionJob.Status.RUNNING
        job.started_at = timezone.now()
        job.save(update_fields=["status", "started_at", "log"])
        # Simulate work (could be actual parsing later)
        # Here we just log and mark succeeded.
        logger.info(f"Ingestion job {job_id} started for textbook {job.textbook_id}")
        # TODO: real parsing logic goes here.
        job.status = IngestionJob.Status.SUCCEEDED
        job.finished_at = timezone.now()
        job.log += f"\n[{datetime.utcnow().isoformat()}] Ingestion completed."
        job.save(update_fields=["status", "finished_at", "log"])
        logger.info(f"Ingestion job {job_id} completed")
    except IngestionJob.DoesNotExist:
        logger.error(f"Ingestion job {job_id} not found")

# ---------------------------------------------------------------------------
# Corpus index building task (placeholder implementation)
# ---------------------------------------------------------------------------
@task(priority=5, context=True)
def build_corpus_index_task(corpus_id: int):
    """Background task that builds the search index for a CorpusVersion.
    The real implementation would iterate over all chunks (excluding held‑out
    lessons), compute embeddings / BM25 structures, and write files to the
    index_path.  Here we simulate progress and set the status to READY.
    """
    try:
        corpus = CorpusVersion.objects.select_for_update().get(pk=corpus_id)
        corpus.status = CorpusVersion.Status.BUILDING
        corpus.build_progress = 0
        corpus.save(update_fields=["status", "build_progress"])
        logger.info(f"Started building index for corpus {corpus_id}")
        # Simulate progress – in a real job this would be a loop updating
        # `build_progress` periodically.
        corpus.build_progress = 100
        corpus.status = CorpusVersion.Status.READY
        corpus.built_at = timezone.now()
        corpus.save(update_fields=["status", "build_progress", "built_at"])
        logger.info(f"Corpus {corpus_id} index built and ready")
    except CorpusVersion.DoesNotExist:
        logger.error(f"CorpusVersion {corpus_id} not found")
