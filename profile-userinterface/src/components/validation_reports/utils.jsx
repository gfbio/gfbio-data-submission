const getValidationStatusIcon = (allStates) => {
    if (!allStates) {
        return <i className="fa fa-question-circle-o" aria-hidden="true" />;
    }

    if (allStates.includes(null) || allStates.includes("PENDING")) {
        return <span className="pe-2" aria-hidden="true">
                <i className="fa fa-spinner fa-spin p-0" aria-hidden="true" />
            </span>;
    }
    else if (allStates.includes("ERROR")) {
        return <i className="fa fa-times-circle pe-2 status-error" aria-hidden="true" />;
    }
    else if (allStates.includes("WARNING")) {
        return <i className="fa fa-exclamation-triangle pe-2 status-warning" aria-hidden="true" />;
    }
    else if (allStates.includes("INFO")) {
        return <i className="fa fa-info-circle pe-2 status-info" aria-hidden="true" />;
    }
    else if (allStates.includes("INCONCLUSIVE")) {
        return <i className="fa fa-question-circle-o pe-2 status-inconclusive" aria-hidden="true" />;
    }
    else {
        return <i className="fa fa-check-circle pe-2 status-success" aria-hidden="true" />;
    }
};

export default getValidationStatusIcon;