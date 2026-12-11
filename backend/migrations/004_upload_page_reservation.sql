ALTER TABLE document_uploads ADD COLUMN page_count INTEGER CHECK (page_count > 0);
