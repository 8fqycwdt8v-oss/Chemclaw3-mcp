# Notice for the real-crop data

`real_crops_manifest.csv` and `real_crops_results.csv` record an evaluation of the `ocsr` server on
34 crops taken from third-party datasets (see `../README.md`, "Measured on real document crops").
The images are not in this repository and are not redistributed.

- The per-row `licence`, `licence_note` and `attribution` columns govern that row's label
  (`label_smiles`) and identifiers (`source_id`, hashes). This repository's licence does not
  relicense them.
- Rows of the `clef` stratum carry no label and no reading: no terms for the CLEF-IP 2012 images and
  labels were found, so only the source id, hashes, sizes and the pass/fail outcome are kept.
- Rows of the `hdm` stratum come from "DECIMER - Hand-drawn molecule images dataset" (Zenodo
  7617107, CC BY 4.0, https://creativecommons.org/licenses/by/4.0/). The images were re-encoded as
  RGB PNG and a random subset was used; the label SMILES are the dataset's.
- Rows of the `usptoclean` and `uspto` strata come from US patent drawings and USPTO MolFiles. US
  patent text and drawings are typically not subject to copyright restrictions, with limited
  exceptions (USPTO). `usptoclean` is redistributed by its dataset under CDLA-Permissive-1.0
  (https://cdla.dev/permissive-1-0/); the Rajan et al. (2020) USPTO set is cited from its primary
  source (doi:10.1186/s13321-020-00465-0), its Hugging Face mirror states no licence.
- This is a note on provenance, not legal advice. Where a column says `unknown` or `unclear`, nothing
  more is known to the author.
