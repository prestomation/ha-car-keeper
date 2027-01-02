# Import and export

Car Keeper data goes in the export of Home Keeper. Car Keeper is a companion of Home Keeper
that supports import and export. Use the export as a backup, or to move the cars to a new
Home Assistant.

## Export the cars

1. Open the Home Keeper panel, then **Settings → Import and export**.
2. In the part for the export, make sure that **Car Keeper** is checked.
3. Select **Export data (.yaml)** or **Export bundle (.zip)**.

The file has a `car_keeper` section with the cars, the jobs, the service records, the
readings and the settings. The
[Home Keeper guide](https://prestomation.github.io/ha-home-keeper/docs/guide/import-export)
gives the steps for each kind of file.

The export does not include these fields:

- the ids of the Home Keeper tasks and appliances
- the Home Keeper completions of a service record
- the photo of a car
- the date when a job was last done, because the service history gives it again

## Import the cars

1. Open the Home Keeper panel, then **Settings → Import and export**.
2. In the part for the import, select the file.
3. Read the preview. It shows how many records are new and how many change.
4. Select **Import**.

Make an export before you import. There is no undo.

## How an import matches a record

An import adds a record, or updates the record that it matches. It never deletes a record.

| Record | Match, in this order |
|---|---|
| Car | The id, then the VIN, then the name. |
| Job | The id, then the car and the name. |

An import changes only the fields that the file has. Each other field of the record stays,
such as the VIN and the plate. A car that you have keeps its distance unit, and the import
converts each distance of the file to it.

An old file does not take the odometer back. If the odometer of the car has a newer reading
than the file, it stays. The older readings of the file go in the history of the car.

If the odometer of a car reads a sensor that this Home Assistant does not have, the car
gets a typed odometer. The import report has a warning for that car.

A job with no interval and no date comes in with a warning. It is never due until you give it
one.

Car Keeper checks each record of the file with the same rules as the Cars tab. For a record with an error, the report names the
field. The import then writes no change.

An import of an export into the same Home Assistant changes no record.

## Services

An admin can also use the services `car_keeper.export_data` and `car_keeper.import_data`.
`import_data` takes `dry_run: true` to make a preview with no change. Read
[Services](services.md).
