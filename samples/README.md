`cloud-computing-demo.pdf` contains original sample material written for this prototype,
not official course notes or copied textbook material. It has four deliberate topic pages:

1. Replication and fault tolerance
2. Containers and orchestration
3. Event streaming and consumer groups
4. Persistent storage

Recreate it with `python scripts/generate_sample_pdf.py`. ReportLab's invariant mode makes
the generated file deterministic. Run the bundled sample with
`docker compose run --rm cli demo`. The generator's text is also the editable
source of the notes. The sample is included in the CLI image.
