"""#258: research passages name their publisher from the manifest, so CFPB-MISINFO-2025 reads as CFP Board."""
from cee.answer.llm import _chunk, source_owner
from cee.answer.reduce import source_line
from cee.ingest.manifest import publisher_of
from cee.retrieve.fts import Hit


def _hit(doc_id, entity=None, doc_type="research"):
    return Hit(f"{doc_id}#1", doc_id, entity, None, doc_type, 5, "2025-06-06", None, "Intro", 2, 0.1, "text")


def test_manifest_publisher_of_the_cfp_board_report():
    assert publisher_of("CFPB-MISINFO-2025") == "CFP Board"
    assert publisher_of("NO-SUCH-DOC") == ""


def test_research_header_names_the_publisher_in_map_and_reduce_inputs():
    h = _hit("CFPB-MISINFO-2025")
    assert 'source="Research (publisher: CFP Board) research,' in _chunk(h)
    assert 'from="Research (publisher: CFP Board) research,' in source_line(h)


def test_firm_documents_and_unknown_research_keep_their_old_header():
    assert source_owner(_hit("EDJ-10K-2025", entity="EDJ", doc_type="10-K")) == "EDJ"
    assert source_owner(_hit("NO-SUCH-DOC")) == "Research"
